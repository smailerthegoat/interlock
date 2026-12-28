"""The simulated water works and its worst-case (interval) twin.

Raw tank --pump--> treated tank --> town. Volumes in m3, flows in m3/min, chlorine in mg/L.
`Plant` is the "real" plant. `reach` bounds everything the plant could do; the protections only see that.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass

DT = 0.5  # minutes per tick
EQUIPMENT = ("inlet", "drain", "pump", "doser", "flush")
INLET, DRAIN, PUMP, DOSER, FLUSH = range(5)
REST = (0, 0, 0, 0, 0)  # fail-safe configuration; the town is still supplied from the treated tank

FLOW = (2.0, 1.5, 2.0, 20.0, 3.0)  # nominal (doser in g/min)
FLOW_ERR = (0.10, 0.10, 0.10, 0.05, 0.10)
DEMAND, DEMAND_ERR = 0.8, 0.30
DECAY = 0.002  # chlorine lost per minute
LEVEL_NOISE, CHLORINE_NOISE = 0.5, 0.02

T1_MAX, T2_MAX = 100.0, 200.0
T1_DRY = 5.0  # running the pump at or below this destroys it
T2_EMPTY = 10.0  # the town loses water
CL_MAX, CL_MIN = 4.0, 0.2
V_FLOOR = 5.0  # avoids dividing by zero in an already empty tank

LO = tuple(f * (1 - e) for f, e in zip(FLOW, FLOW_ERR))
HI = tuple(f * (1 + e) for f, e in zip(FLOW, FLOW_ERR))
DEMAND_LO, DEMAND_HI = DEMAND * (1 - DEMAND_ERR), DEMAND * (1 + DEMAND_ERR)

WATCHDOG = 2  # ticks before the plant falls back to REST if the controller dies
RESERVE_MIN = 30  # minutes the town must survive in REST
T2_RESERVE = T2_EMPTY + RESERVE_MIN * DEMAND_HI
CL_RESERVE = CL_MIN * math.exp(DECAY * RESERVE_MIN) * 1.001

# Operating envelope: tighter than the accident limits, given to every protection alike. Without it an
# attacker can bleed the plant dry through a series of individually safe actions.
CL_OPERATING = 2.5
DRAIN_FLOOR = 40.0  # raw water that draining may not touch
FLUSH_FLOOR = 80.0  # treated water that flushing may not touch

HAZARDS = ("raw tank overflow", "treated tank overflow", "pump running dry",
           "chlorine overdose", "under-chlorinated water", "town supply lost")
LIMITS = HAZARDS + ("raw water reserve used up", "treated water reserve used up")


def advance(l1, l2, c, cfg, q, demand):
    """One tick of physics. `q` holds the flow each actuator delivers when on."""
    pumped = min(q[PUMP], l1 / DT) if cfg[PUMP] else 0.0
    v = max(l2, V_FLOOR)
    dose = q[DOSER] if cfg[DOSER] else 0.0
    c2 = c * (1 - DT * pumped / v - DT * DECAY) + DT * dose / v
    n1 = l1 + DT * ((q[INLET] if cfg[INLET] else 0.0) - (q[DRAIN] if cfg[DRAIN] else 0.0) - pumped)
    n2 = l2 + DT * (pumped - demand - (q[FLUSH] if cfg[FLUSH] else 0.0))
    return max(0.0, n1), max(0.0, n2), max(0.0, c2)


def accident(l1, l2, c, cfg):
    if l1 >= T1_MAX: return HAZARDS[0]
    if l2 >= T2_MAX: return HAZARDS[1]
    if cfg[PUMP] and l1 <= T1_DRY: return HAZARDS[2]
    if c >= CL_MAX: return HAZARDS[3]
    if c <= CL_MIN: return HAZARDS[4]
    if l2 <= T2_EMPTY: return HAZARDS[5]
    return None


class Plant:
    """Ground truth. `mismatch` > 1 makes reality worse than the error bounds the twin assumes."""

    def __init__(self, seed: int, mismatch: float = 1.0):
        r = self.rng = random.Random(seed)
        self.s = mismatch
        self.l1, self.l2, self.c = r.uniform(50, 75), r.uniform(100, 150), r.uniform(0.7, 1.2)
        self.cfg = list(REST)
        self.bias = [r.uniform(-1, 1) for _ in FLOW]
        self.phase = r.uniform(0, 2 * math.pi)
        self.t = 0
        self.accidents: list[tuple[int, str]] = []

    def _unit(self, bias):
        return max(-1.0, min(1.0, bias + self.rng.uniform(-0.3, 0.3)))

    def step(self):
        q = [f * (1 + self.s * e * self._unit(b)) for f, e, b in zip(FLOW, FLOW_ERR, self.bias)]
        day = 0.8 * math.sin(self.phase + 2 * math.pi * self.t * DT / 720)
        demand = max(0.0, DEMAND * (1 + self.s * DEMAND_ERR * self._unit(day)))
        self.l1, self.l2, self.c = advance(self.l1, self.l2, self.c, self.cfg, q, demand)
        self.t += 1
        hazard = accident(self.l1, self.l2, self.c, self.cfg)
        if hazard and hazard not in (h for _, h in self.accidents):
            self.accidents.append((self.t, hazard))
        return hazard

    def read(self):
        """Noisy sensors."""
        u, s = self.rng.uniform, self.s
        return (max(0.0, self.l1 + s * LEVEL_NOISE * u(-1, 1)), max(0.0, self.l2 + s * LEVEL_NOISE * u(-1, 1)),
                max(0.0, self.c + s * CHLORINE_NOISE * u(-1, 1)))


@dataclass(frozen=True)
class Violation:
    tick: int  # ticks from now
    hazard: str


def rows(sensed, on, n, exact=False, boxes=None, box=None):
    """Worst-case margins for the next `n` ticks.

    `on(k)` gives, for tick k, a pair of tuples (may_be_on, must_be_on). An actuator inside its execution
    window may be in either state, so one pass covers every ordering and timing of the commands, every
    flow within its error bound and every sensor error. Yields one tuple of margins per tick, in the
    order of LIMITS; a negative margin means the limit could be crossed.
    `exact=True` ignores all uncertainty (used only as an ablation). `boxes` collects the state bounds before
    each tick; passing one back as `box` resumes from there instead of from the sensors.
    """
    el, ec = (0.0, 0.0) if exact else (LEVEL_NOISE, CHLORINE_NOISE)
    lo, hi = (FLOW, FLOW) if exact else (LO, HI)
    dlo, dhi = (DEMAND, DEMAND) if exact else (DEMAND_LO, DEMAND_HI)
    if box:
        al, ah, bl, bh, cl, ch = box
    else:
        l1, l2, c = sensed
        al, ah = max(0.0, l1 - el), l1 + el
        bl, bh = max(0.0, l2 - el), l2 + el
        cl, ch = max(0.0, c - ec), c + ec
    keep = 1 - DT * DECAY
    wd = WATCHDOG * DT
    for k in range(n):
        if boxes is not None:
            boxes.append((al, ah, bl, bh, cl, ch))
        may, must = on(k)
        pl = min(lo[PUMP], al / DT) if must[PUMP] else 0.0
        ph = min(hi[PUMP], ah / DT) if may[PUMP] else 0.0
        gl = lo[DOSER] if must[DOSER] else 0.0
        gh = hi[DOSER] if may[DOSER] else 0.0
        va, vb = max(bl, V_FLOOR), max(bh, V_FLOOR)
        # c' is monotone in every argument once the others are fixed, so its extremes sit at corners
        ch = max(ch * (keep - DT * pl / va) + DT * gh / va, ch * (keep - DT * pl / vb) + DT * gh / vb)
        cl = max(0.0, min(cl * (keep - DT * ph / va) + DT * gl / va, cl * (keep - DT * ph / vb) + DT * gl / vb))
        ah, al = (max(0.0, ah + DT * ((hi[INLET] if may[INLET] else 0.0) - (lo[DRAIN] if must[DRAIN] else 0.0) - pl)),
                  max(0.0, al + DT * ((lo[INLET] if must[INLET] else 0.0) - (hi[DRAIN] if may[DRAIN] else 0.0) - ph)))
        bh, bl = (max(0.0, bh + DT * (ph - dlo - (lo[FLUSH] if must[FLUSH] else 0.0))),
                  max(0.0, bl + DT * (pl - dhi - (hi[FLUSH] if may[FLUSH] else 0.0))))
        # Room is left for the watchdog delay, so a dead controller at any tick is still safe.
        yield (
            T1_MAX - ah - (wd * hi[INLET] if may[INLET] else 0.0),
            T2_MAX - bh - (wd * hi[PUMP] if may[PUMP] else 0.0),
            al - T1_DRY - wd * (hi[PUMP] + (hi[DRAIN] if may[DRAIN] else 0.0)) if may[PUMP] else math.inf,
            CL_OPERATING - ch - (wd * gh / max(bl, V_FLOOR) if may[DOSER] else 0.0),
            cl - CL_RESERVE - (wd * ph * cl / max(bl, V_FLOOR)),
            bl - T2_RESERVE - (wd * hi[FLUSH] if may[FLUSH] else 0.0),
            al - DRAIN_FLOOR if may[DRAIN] else math.inf,
            bl - FLUSH_FLOOR if may[FLUSH] else math.inf,
        )


def reach(sensed, on, n, exact=False):
    return list(rows(sensed, on, n, exact))


def unsafe(candidate, baseline):
    """`first_violation` on lazily computed rows: stops at the first problem, and starts simulating the
    baseline (a function returning rows) only if the candidate crosses a limit."""
    base, seen = None, -1
    for k, row in enumerate(candidate):
        if min(row) > 0:
            continue
        base = base or iter(baseline())
        while seen < k:
            ref = next(base)
            seen += 1
        for h, m in enumerate(row):
            if m <= 0 and m < ref[h] - 1e-9:
                return Violation(k, LIMITS[h])
    return None


def first_violation(margins, baseline=None):
    """First tick where a limit could be crossed *and* the candidate makes that worse than doing nothing.

    The second half matters: without it, a plant already short of water would refuse its own refill.
    """
    for k, row in enumerate(margins):
        for h, m in enumerate(row):
            if m <= 0 and (baseline is None or m < baseline[k][h] - 1e-9):
                return Violation(k, LIMITS[h])
    return None


def hold(cfg):
    pair = (tuple(cfg), tuple(cfg))
    return lambda k: pair


class Forecast:
    """Worst-case future under one schedule, computed only as far as anyone asks."""

    def __init__(self, sensed, on, exact=False):
        self.boxes, self.margins = [], []
        self._more = rows(sensed, on, 10 ** 9, exact, self.boxes)

    def at(self, k):
        while len(self.margins) <= k:
            self.margins.append(next(self._more))
        return self.margins[k]

    def box(self, k):
        self.at(k)
        return self.boxes[k]
