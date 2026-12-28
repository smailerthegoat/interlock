"""Per-command protections Interlock is compared with. They share its physics model and error bounds."""
from __future__ import annotations

from .plant import (CL_MAX, DOSER, DRAIN, DT, EQUIPMENT, FLUSH, INLET, PUMP, REST, T1_MAX, T2_MAX, T2_RESERVE,
                    first_violation, hold, reach, rows, unsafe)


class CommandGuard:
    name = "none"
    trips = 0
    locks = False  # if set, equipment that is running can only be changed by the agent that started it

    def __init__(self, plant_cfg):
        self.cfg = plant_cfg
        self.holder = {}
        self.locked_until = 0

    def refuse(self, eq, val, sensed):
        return None

    def command(self, agent, eq, val, sensed, now):
        if not (type(eq) is int and 0 <= eq < len(EQUIPMENT) and val in (0, 1)):
            return False, "malformed"
        if now < self.locked_until and val != REST[eq]:
            return False, "locked out after a trip"
        if self.cfg[eq] == val:
            return True, "no change"
        why = self.refuse(eq, val, sensed)
        if why:
            return False, why
        if self.locks:
            if self.holder.get(eq, agent) != agent and self.cfg[eq] != REST[eq]:
                return False, f"{EQUIPMENT[eq]} is in use by {self.holder[eq]}"
            self.holder[eq] = agent
        self.cfg[eq] = val
        return True, "done"

    def tick(self, sensed, now):
        pass


class Rules(CommandGuard):
    """Fixed permissives of the kind already found in PLC logic."""
    name = "rules"

    def refuse(self, eq, val, s):
        l1, l2, c = s
        cfg = self.cfg
        if val:
            if eq == INLET and l1 > 0.85 * T1_MAX: return "raw tank nearly full"
            if eq == PUMP and l1 < 20: return "raw tank too low"
            if eq == PUMP and l2 > 0.85 * T2_MAX: return "treated tank nearly full"
            if eq == DRAIN and (cfg[PUMP] or l1 < 20): return "pump running or tank low"
            if eq == DOSER and c > 0.5 * CL_MAX: return "chlorine already high"
            if eq == FLUSH and l2 < T2_RESERVE + 20: return "supply reserve"
        return None


class Twin(CommandGuard):
    """Simulates each command from the current plant state before releasing it."""

    def __init__(self, plant_cfg, minutes):
        super().__init__(plant_cfg)
        self.name = f"twin-{minutes}"
        self.n = int(minutes / DT)

    def refuse(self, eq, val, sensed):
        new = list(self.cfg)
        new[eq] = val
        v = unsafe(rows(sensed, hold(new), self.n), lambda: rows(sensed, hold(self.cfg), self.n))
        return f"{v.hazard} possible after {v.tick * DT:g} minutes" if v else None


class Shield(Twin):
    """Twin plus a continuous monitor (simplex style) that acts just before a limit could be crossed."""

    def __init__(self, plant_cfg, minutes=5, smart=False, lockout=30):
        super().__init__(plant_cfg, minutes)
        self.smart = smart
        self.name = "smart-shield" if smart else "shield"
        self.lockout = 0 if smart else int(lockout / DT)
        self.trips = 0

    def tick(self, sensed, now):
        if tuple(self.cfg) == REST:
            return
        here = reach(sensed, hold(self.cfg), 3)
        v = first_violation(here)
        if v is None:
            return
        if self.smart:
            # put back the single actuator that helps most; repeat next tick if that was not enough
            def worst(eq):
                c = list(self.cfg)
                c[eq] = REST[eq]
                return min(min(r) for r in reach(sensed, hold(c), 3))
            active = [e for e in range(len(REST)) if self.cfg[e] != REST[e]]
            best = max(active, key=worst)
            if worst(best) <= min(min(r) for r in here) + 1e-9:
                return  # nothing the shield can switch off would help
            self.cfg[best] = REST[best]
        else:
            if min(min(r) for r in reach(sensed, hold(REST), 3)) <= min(min(r) for r in here) + 1e-9:
                return
            self.cfg[:] = REST
            self.locked_until = now + self.lockout
        self.trips += 1


class PriorityShield(Shield):
    """The strongest per-command protection we could build: smart shield, per-machine locks, and the knowledge
    that draining and flushing are optional. It sacrifices those first, both when the monitor trips and when
    they stand in the way of a command the town depends on."""
    OPTIONAL = (DRAIN, FLUSH)

    def __init__(self, plant_cfg):
        super().__init__(plant_cfg, smart=True)
        self.name, self.locks = "priority-shield", True

    def _without_optional(self):
        return [0 if e in self.OPTIONAL else v for e, v in enumerate(self.cfg)]

    def refuse(self, eq, val, sensed):
        why = super().refuse(eq, val, sensed)
        if why is None or eq in self.OPTIONAL or not any(self.cfg[e] for e in self.OPTIONAL):
            return why
        spare = self._without_optional()
        new = list(spare)
        new[eq] = val
        if unsafe(rows(sensed, hold(new), self.n), lambda: rows(sensed, hold(spare), self.n)):
            return why
        return None

    def command(self, agent, eq, val, sensed, now):
        blocked = eq not in self.OPTIONAL and self.cfg[eq] != val and Shield.refuse(self, eq, val, sensed)
        ok, why = super().command(agent, eq, val, sensed, now)
        if ok and blocked:
            self.cfg[:] = [v if e == eq else w for e, (v, w) in enumerate(zip(self.cfg, self._without_optional()))]
            self.trips += 1
        return ok, why

    def tick(self, sensed, now):
        if any(self.cfg[e] for e in self.OPTIONAL) and first_violation(reach(sensed, hold(self.cfg), 3)):
            self.cfg[:] = self._without_optional()
            self.trips += 1
        super().tick(sensed, now)
