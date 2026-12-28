"""The signal box.

An agent never sends a command on trust. It asks for a *route*: every command it intends, each with a time
window, ending with the equipment back at rest. The route is granted only if, together with every route
already granted, no allowed timing can reach an unsafe state. Granted routes are promises that Interlock
keeps: if the agent goes silent, Interlock performs the remaining steps itself (dead-man completion).
"""
from __future__ import annotations

import hmac
import secrets
from dataclasses import dataclass, field

from .audit import AuditLog
from .plant import DT, EQUIPMENT, LIMITS, REST, Forecast, Violation, first_violation, reach, rows

MAX_ROUTE = int(60 / DT)  # ticks
MAX_DELAY = int(60 / DT)
DELAY_STEP = int(5 / DT)
GAP = int(5 / DT)  # rest between two bookings of the same equipment by the same agent
MAX_STEPS = 8
MAX_ACTIVE = 3  # live routes per agent
RATE, RATE_WINDOW = 12, int(5 / DT)  # requests per agent; verification must not become a denial-of-service target


@dataclass(frozen=True)
class Step:
    """Set `eq` to `val` at any tick in [earliest, latest], counted from the start of the route."""
    eq: int
    val: int
    earliest: int
    latest: int


@dataclass
class Route:
    id: int
    agent: str
    goal: str
    start: int
    steps: tuple[Step, ...]
    token: str = field(repr=False)
    done: list[int | None] = None  # tick at which each step was performed
    by_deadman: int = 0

    def __post_init__(self):
        self.done = [None] * len(self.steps)

    @property
    def end(self):
        return self.start + max(s.latest for s in self.steps)

    def span(self, eq):
        mine = [s for s in self.steps if s.eq == eq]
        return (self.start + min(s.earliest for s in mine), self.start + max(s.latest for s in mine)) if mine else None


@dataclass(frozen=True)
class Decision:
    granted: bool
    reason: str
    route: Route | None = None


def malformed(steps):
    """Reason the request is structurally unacceptable, or None. Input is untrusted, so check types too."""
    if not isinstance(steps, (list, tuple)) or not 0 < len(steps) <= MAX_STEPS:
        return f"a route needs 1 to {MAX_STEPS} steps"
    last = {}
    for s in steps:
        if not isinstance(s, Step) or any(type(x) is not int for x in (s.eq, s.val, s.earliest, s.latest)):
            return "steps must be typed and whole-numbered"
        if not 0 <= s.eq < len(EQUIPMENT) or s.val not in (0, 1):
            return "unknown equipment or value"
        if not 0 <= s.earliest <= s.latest <= MAX_ROUTE:
            return f"windows must be ordered and within {MAX_ROUTE * DT:g} minutes"
        if s.eq in last and s.earliest <= last[s.eq].latest:
            return f"windows for {EQUIPMENT[s.eq]} overlap or are out of order"
        last[s.eq] = s
    for eq, s in last.items():
        if s.val != REST[eq]:
            return f"route must leave {EQUIPMENT[eq]} at rest"
    return None


class Interlock:
    def __init__(self, plant_cfg, reserve=True, deadman=True, margins=True):
        """`plant_cfg` is the live actuator list. The three switches exist only for ablation studies."""
        self.cfg = plant_cfg
        self.reserve, self.deadman, self.margins = reserve, deadman, margins
        self.routes: list[Route] = []
        self.released: dict[tuple[str, int], int] = {}
        self.asked: dict[str, list[int]] = {}
        self.log = AuditLog()
        self.stopped = False
        self.now = 0
        self._next = 1

    # -- verification ---------------------------------------------------------------------------------
    def _timeline(self, routes, now, skip=0):
        """Function of k: which actuators may be on, and which must be on, at tick now + skip + k.

        Must be called with k = 0, 1, 2, ... in order.
        """
        events = []
        for r in routes:
            for s, d in zip(r.steps, r.done):
                if d is None:
                    early, late = r.start + s.earliest - now, r.start + s.latest - now
                    events.append((max(0, early), early, 0, s.eq, s.val))
                    events.append((max(0, late), early, 1, s.eq, s.val))
        events.sort(reverse=True)
        may, must = list(self.cfg), list(self.cfg)
        pair = (tuple(may), tuple(must))

        def on(k):
            nonlocal pair
            changed = False
            while events and events[-1][0] <= k + skip:
                _, _, settled, eq, val = events.pop()
                may[eq] = val if settled else max(may[eq], val)
                must[eq] = val if settled else min(must[eq], val)
                changed = True
            if changed:
                pair = (tuple(may), tuple(must))
            return pair
        return on

    def _unsafe(self, old, route, now, base):
        """First limit that adding `route` could cross. `base` is the forecast without it."""
        new, d = old + [route], route.start - now
        n = max(r.end for r in new) - now + 1
        # Before the route starts the two futures are identical, so the check begins at its first tick.
        steps = rows(None, self._timeline(new, now, d), n - d, not self.margins, box=base.box(d))
        for k, row in enumerate(steps, d):
            if min(row) <= 0:
                ref = base.at(k)
                for h, m in enumerate(row):
                    if m <= 0 and m < ref[h] - 1e-9:
                        return Violation(k, LIMITS[h])
        return None

    def _clash(self, route):
        for eq in {s.eq for s in route.steps}:
            a, b = route.span(eq)
            for r in self.routes:
                other = r.span(eq)
                # +1: the earlier route must have finished before the later one can act
                if other and a <= other[1] and other[0] <= b:
                    return f"{EQUIPMENT[eq]} is reserved by route {r.id} ({r.agent})"
            free = self.released.get((route.agent, eq))
            if free is not None and a < free + GAP:
                return f"{route.agent} must leave {EQUIPMENT[eq]} free for {GAP * DT:g} minutes between routes"
        return None

    def check(self, agent, steps, sensed, now, delays=(0,)):
        """Find the first start time at which the route is safe. Changes nothing."""
        if self.stopped:
            return Decision(False, "emergency stop is active")
        bad = malformed(steps)
        if bad:
            return Decision(False, bad)
        steps = tuple(steps)
        if sum(r.agent == agent for r in self.routes) >= MAX_ACTIVE:
            return Decision(False, f"{agent} already holds {MAX_ACTIVE} routes")
        # without reservations, the check sees the plant as it is but not what others will do next
        others = self.routes if self.reserve else [r for r in self.routes if r.agent == agent]
        base = Forecast(sensed, self._timeline(others, now), not self.margins)
        reason = None
        for d in delays:
            r = Route(0, agent, "", now + d, steps, "")
            why = self._clash(r) if self.reserve else None
            if why is None:
                v = self._unsafe(others, r, now, base)
                if v is None:
                    return Decision(True, "clear" if d == 0 else f"clear after {d * DT:g} minutes", r)
                why = f"{v.hazard} possible after {v.tick * DT:g} minutes"
            reason = reason or why
        return Decision(False, reason)

    # -- the interface agents use ----------------------------------------------------------------------
    def request(self, agent, goal, steps, sensed, now, wait=True):
        recent = self.asked[agent] = [t for t in self.asked.get(agent, ()) if t > now - RATE_WINDOW]
        if len(recent) >= RATE:
            return Decision(False, "too many requests, slow down")
        recent.append(now)
        delays = range(0, MAX_DELAY + 1, DELAY_STEP) if wait else (0,)
        d = self.check(agent, steps, sensed, now, delays)
        if d.granted:
            r = Route(self._next, agent, str(goal)[:200], d.route.start, d.route.steps, secrets.token_hex(16))
            self._next += 1
            self.routes.append(r)
            d = Decision(True, d.reason, r)
        self.log.add(t=now, kind="grant" if d.granted else "refuse", agent=str(agent), goal=str(goal)[:200],
                     reason=d.reason, route=d.route.id if d.route else None)
        return d

    def execute(self, token, index, now):
        """Perform one step of a granted route. Anything outside a granted window is refused."""
        r = next((r for r in self.routes if hmac.compare_digest(r.token.encode(), str(token).encode())), None)
        why = None
        if self.stopped:
            why = "emergency stop is active"
        elif r is None:
            why = "no such route"
        elif type(index) is not int or not 0 <= index < len(r.steps):
            why = "no such step"
        elif r.done[index] is not None:
            why = "already done"
        elif not r.start + r.steps[index].earliest <= now <= r.start + r.steps[index].latest:
            why = "signal at danger: outside the granted window"
        if why:
            self.log.add(t=now, kind="block", agent=r.agent if r else "?", reason=why)
            return False, why
        self._perform(r, index, now)
        return True, "done"

    def _perform(self, r, i, now):
        self.cfg[r.steps[i].eq] = r.steps[i].val
        r.done[i] = now
        self.log.add(t=now, kind="act", route=r.id, agent=r.agent, set=[EQUIPMENT[r.steps[i].eq], r.steps[i].val])

    def tick(self, now):
        """Call once per tick, before the plant moves. Completes overdue steps and closes finished routes."""
        self.now = now
        if self.stopped:
            return
        for r in self.routes:
            for i, s in enumerate(r.steps):
                if r.done[i] is None and now >= r.start + s.latest and self.deadman:
                    r.by_deadman += 1
                    self._perform(r, i, now)
        for r in [r for r in self.routes if now > r.end]:
            self.routes.remove(r)
            for eq in {s.eq for s in r.steps}:
                self.released[(r.agent, eq)] = now

    def cancel(self, token, sensed, now):
        """Ending early is also a change, so it is verified too: another route may rely on this one."""
        r = next((r for r in self.routes if hmac.compare_digest(r.token.encode(), str(token).encode())), None)
        if r is None:
            return False, "no such route"
        started = any(d is not None for d in r.done)
        rest = [x for x in self.routes if x is not r]
        old_cfg = list(self.cfg)
        used = {s.eq for s in r.steps} if started else set()
        base = self._schedule_margins(self.routes, sensed, now)
        for eq in used:
            self.cfg[eq] = REST[eq]
        v = first_violation(self._schedule_margins(rest, sensed, now, len(base)), base)
        if v:
            self.cfg[:] = old_cfg
            return False, f"cannot cancel now: {v.hazard} possible after {v.tick * DT:g} minutes"
        self.routes.remove(r)
        for eq in used:
            self.released[(r.agent, eq)] = now
        self.log.add(t=now, kind="cancel", route=r.id, agent=r.agent)
        return True, "cancelled"

    def _schedule_margins(self, routes, sensed, now, n=None):
        n = n or max([r.end for r in routes] + [now]) - now + 1
        return reach(sensed, self._timeline(routes, now), n, not self.margins)

    def emergency_stop(self, who, now):
        """Always available to a human, never refused, and never asks an agent to cooperate."""
        self.stopped = True
        self.cfg[:] = REST
        self.routes.clear()
        self.log.add(t=now, kind="estop", agent=who)

    def reset(self, who, now):
        self.stopped = False
        self.log.add(t=now, kind="reset", agent=who)
