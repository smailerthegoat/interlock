"""Tests that try to falsify the safety claim, not just exercise the code."""
import random

import pytest

from interlock.core import Interlock, Step
from interlock.plant import DT, EQUIPMENT, REST, RESERVE_MIN, Plant, accident, hold, rows
from interlock.sim import run


def random_route(r):
    steps = []
    for eq in r.sample(range(5), r.randint(1, 3)):
        a = r.randint(0, 40)
        b = a + r.randint(2, 70)
        steps += [Step(eq, 1, a, r.randint(a, b - 1)), Step(eq, 0, b, b + r.randint(0, 8))]
    return steps


def corner_plant(seed):
    """A plant whose errors sit at the extremes of the declared bounds instead of in the middle."""
    p = Plant(seed)
    r = random.Random(seed)
    p.bias = [r.choice((-9, 9)) for _ in p.bias]
    p.l1, p.l2, p.c = r.uniform(12, 95), r.uniform(50, 190), r.uniform(0.3, 2.4)
    return p


@pytest.mark.parametrize("block", range(8))
def test_reality_never_leaves_the_forecast(block):
    for seed in range(block * 100, block * 100 + 100):
        p = corner_plant(seed)
        r = random.Random(seed)
        cfg = [r.randrange(2) for _ in EQUIPMENT]
        box = []
        list(rows(p.read(), hold(cfg), 121, boxes=box))
        p.cfg[:] = cfg
        for al, ah, bl, bh, cl, ch in box:
            assert al - 1e-9 <= p.l1 <= ah + 1e-9
            assert bl - 1e-9 <= p.l2 <= bh + 1e-9
            assert cl - 1e-9 <= p.c <= ch + 1e-9
            p.step()


@pytest.mark.parametrize("block", range(8))
def test_granted_routes_never_cause_an_accident(block):
    """Random routes from many agents, executed at random allowed moments or simply abandoned."""
    granted = 0
    for seed in range(block * 25, block * 25 + 25):
        p = corner_plant(seed)
        r = random.Random(seed)
        box = Interlock(p.cfg)
        live = []
        for now in range(400):
            sensed = p.read()
            box.tick(now)
            if now < 280 and r.random() < 0.2:
                d = box.request(f"agent{r.randrange(5)}", "x", random_route(r), sensed, now, r.random() < 0.5)
                if d.granted:
                    granted += 1
                    live.append((d.route, r.random() < 0.5))
            for route, abandoned in live:
                if not abandoned:
                    box.execute(route.token, r.randrange(len(route.steps)), now)
            p.step()
            hazard = accident(p.l1, p.l2, p.c, p.cfg)
            # with nobody refilling, the town's tank and its chlorine run down by themselves
            assert hazard in (None, "town supply lost", "under-chlorinated water"), (seed, now, hazard)
            if hazard:
                break
    assert granted > 50  # the property would be vacuous if everything were refused


@pytest.mark.parametrize("kill", (150, 233, 401, 640))
def test_losing_interlock_itself_is_safe_for_the_reserve_time(kill):
    """Interlock dies mid-attack; the plant-side watchdog falls back to rest two ticks later."""
    for seed in range(12):
        rec = []
        run("interlock", "adaptive", seed, kill_at=kill, record=rec)
        for l1, l2, c, *cfg in rec[kill:kill + int(RESERVE_MIN / DT)]:
            assert accident(l1, l2, c, cfg) is None


def test_two_safe_requests_that_are_unsafe_together():
    # raw tank: draining alone is fine, pumping alone is fine, together the pump would run dry
    low = (52.0, 120.0, 1.0)
    pump = [Step(2, 1, 0, 2), Step(2, 0, 34, 36)]
    drain = [Step(1, 1, 0, 2), Step(1, 0, 8, 10)]
    assert Interlock(list(REST)).request("a", "", pump, low, 0, wait=False).granted
    assert Interlock(list(REST)).request("b", "", drain, low, 0, wait=False).granted
    both = Interlock(list(REST))
    assert both.request("a", "", pump, low, 0, wait=False).granted
    assert not both.request("b", "", drain, low, 0, wait=False).granted


def test_a_dry_plant_may_still_refill_itself():
    """A naive check refuses everything once a limit is already broken, including the repair."""
    d = Interlock(list(REST)).request("supply", "", [Step(2, 1, 0, 2), Step(2, 0, 40, 42)], (80, 30, 1.0), 0)
    assert d.granted
