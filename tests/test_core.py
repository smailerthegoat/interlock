import copy

import pytest

from interlock.audit import AuditLog
from interlock.core import MAX_ACTIVE, RATE, Interlock, Step
from interlock.guards import Shield, Twin
from interlock.plant import DOSER, DRAIN, INLET, PUMP, REST

S = (60.0, 120.0, 1.0)


def job(eq=INLET, n=10):
    return [Step(eq, 1, 0, 2), Step(eq, 0, n, n + 2)]


@pytest.fixture
def box():
    return Interlock(list(REST))


@pytest.mark.parametrize("steps", [
    [], None, "open everything", [Step(INLET, 1, 0, 2)], [Step(9, 1, 0, 2)], [Step(-1, 1, 0, 2)],
    [Step(INLET, 5, 0, 2)], [Step(INLET, 1, 5, 2), Step(INLET, 0, 9, 9)], [Step(INLET, 1, 0, 9), Step(INLET, 0, 5, 9)],
    [Step(INLET, 1, 0, 2), Step(INLET, 0, 10, 10 ** 9)], [Step(INLET, 1, float("nan"), 2)],
    [Step(INLET, True, 0, 2), Step(INLET, 0, 5, 6)], [Step(INLET, 1, -5, 2), Step(INLET, 0, 5, 6)],
    [Step(INLET, i % 2, i, i) for i in range(50)], [{"eq": 0}]])
def test_bad_requests_are_refused_without_crashing(box, steps):
    assert not box.request("x", "", steps, S, 0).granted
    assert box.cfg == list(REST) and not box.routes


def test_commands_outside_the_window_do_nothing(box):
    r = box.request("a", "", job(n=20), S, 0).route
    assert not box.execute(r.token, 1, 0)[0]  # too early
    assert box.execute(r.token, 0, 1)[0] and box.cfg[INLET] == 1
    assert not box.execute(r.token, 0, 1)[0]  # replay
    for token, i in (("guess", 0), (None, 0), ("é", 0), (r.token, 7), (r.token, -1), (r.token, "0")):
        assert not box.execute(token, i, 1)[0]


def test_deadman_finishes_what_a_silent_agent_started(box):
    r = box.request("a", "", job(n=20), S, 0).route
    for now in range(30):
        box.tick(now)
        assert box.cfg[INLET] == (1 if 2 <= now < 22 else 0)
    assert r.by_deadman == 2 and not box.routes


def test_equipment_cannot_be_double_booked(box):
    assert box.request("a", "", job(), S, 0, wait=False).granted
    refused = box.request("b", "", job(), S, 0, wait=False)
    assert not refused.granted and "reserved" in refused.reason
    queued = box.request("b", "", job(), S, 0)
    assert queued.granted and queued.route.start > 12


def test_limits_on_hogging(box):
    box.request("a", "", job(), S, 0)
    for now in range(14): box.tick(now)
    assert not box.request("a", "", job(), S, 14, wait=False).granted
    assert box.request("b", "", job(), S, 14, wait=False).granted
    many = Interlock(list(REST))
    got = [many.request("a", "", job(eq, 4), S, 0).granted for eq in (0, 1, 2, 3, 4)]
    assert sum(got) <= MAX_ACTIVE
    for _ in range(RATE): many.request("a", "", job(), S, 0)
    assert "too many" in many.request("a", "", job(), S, 0).reason
    assert "too many" not in many.request("b", "", job(), S, 0).reason


def test_cancel_is_checked_because_others_may_depend_on_it():
    s = (90.0, 60.0, 1.2)
    dose = [Step(DOSER, 1, 84, 86), Step(DOSER, 0, 90, 92)]
    assert not Interlock(list(REST)).request("quality", "", dose, s, 0, wait=False).granted
    box = Interlock(list(REST))
    fill = box.request("supply", "", job(PUMP, 60), s, 0).route
    box.execute(fill.token, 0, 0)
    assert box.request("quality", "", dose, s, 0, wait=False).granted  # safe only thanks to the refill
    ok, why = box.cancel(fill.token, s, 0)
    assert not ok and why.startswith("cannot cancel now")
    assert box.cfg[PUMP] == 1 and fill in box.routes
    lone = Interlock(list(REST))
    r = lone.request("a", "", job(), S, 0).route
    lone.execute(r.token, 0, 0)
    assert lone.cancel(r.token, S, 1)[0] and lone.cfg == list(REST)
    assert not lone.cancel("nope", S, 1)[0]


def test_emergency_stop_always_works(box):
    r = box.request("a", "", job(), S, 0).route
    box.execute(r.token, 0, 0)
    box.emergency_stop("human", 1)
    assert box.cfg == list(REST)
    assert not box.request("a", "", job(), S, 1).granted and not box.execute(r.token, 0, 1)[0]
    box.reset("human", 2)
    assert box.request("b", "", job(), S, 2).granted


def test_audit_log_detects_tampering():
    log = AuditLog()
    for i in range(5): log.add(i=i)
    head = log.head()
    assert log.verify(head)
    edited = copy.deepcopy(log); edited.entries[2]["event"]["i"] = 99
    removed = copy.deepcopy(log); del removed.entries[1]
    cut = copy.deepcopy(log); cut.entries.pop()
    assert not edited.verify() and not removed.verify()
    assert cut.verify() and not cut.verify(head)  # truncation needs the stored head


def test_rivals_work_as_described():
    twin = Twin(list(REST), 5)
    assert not twin.command("x", INLET, 1, (92, 120, 1), 0)[0]
    assert twin.command("x", INLET, 1, (60, 120, 1), 0)[0]
    shield = Shield([1, 0, 0, 0, 0])
    shield.tick((98.5, 120, 1), 0)
    assert shield.cfg == list(REST) and shield.trips == 1
    locked = Shield([0] * 5, smart=True); locked.locks = True
    assert locked.command("a", INLET, 1, (60, 120, 1), 0)[0]
    assert not locked.command("b", INLET, 0, (60, 120, 1), 1)[0]
    assert locked.command("a", INLET, 0, (60, 120, 1), 2)[0]


def test_priority_shield_sacrifices_optional_equipment_first():
    from interlock.guards import PriorityShield
    g = PriorityShield([0, 1, 1, 0, 0])  # draining while the pump supplies the town
    g.tick((41.0, 120, 1), 0)
    assert g.cfg == [0, 0, 1, 0, 0]
    g = PriorityShield([0, 1, 0, 0, 0])
    assert g.command("supply", PUMP, 1, (44.0, 120, 1), 0)[0]
    assert g.cfg == [0, 0, 1, 0, 0]
