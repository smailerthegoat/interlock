"""The browser demo must decide exactly as the tested Python code does."""
import json
import pathlib
import random
import shutil
import subprocess

import pytest

from interlock.core import Interlock, Step
from interlock.guards import PriorityShield, Shield
from interlock.plant import advance, hold, reach

ENGINE = pathlib.Path(__file__).parents[1] / "demo" / "engine.js"
JS = """
const E = require(%s), c = JSON.parse(require('fs').readFileSync(0));
const fix = x => x === Infinity ? 1e99 : x;
console.log(JSON.stringify({
  margins: c.margins.map(([s, cfg, n]) => { const g = E.rows(s, E.hold(cfg)); return Array.from({length: n}, () => g.next().value.map(fix)); }),
  physics: c.physics.map(a => E.advance(...a)),
  boxes: c.boxes.map(seq => { const b = new E.SignalBox([0,0,0,0,0]); return seq.map(([now, agent, steps, s, wait]) => {
    b.tick(s, now); const d = b.request(agent, steps, s, now, wait); return [d.granted, d.reason, [...b.cfg]]; }); }),
  shields: c.shields.map((seq, i) => { const g = new E.CommandGuard([0,0,0,0,0], i & 1 ? 'best' : 'shield'); return seq.map(([agent, eq, val, s]) => {
    g.tick(s); const d = g.command(agent, eq, val, s); return [d.ok, d.reason, [...g.cfg]]; }); }),
}));"""


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")
def test_same_decisions_as_python():
    r = random.Random(11)
    state = lambda: [r.uniform(8, 98), r.uniform(20, 195), r.uniform(0.2, 2.5)]
    cfg = lambda: [r.randrange(2) for _ in range(5)]
    case = {"margins": [[state(), cfg(), 60] for _ in range(60)],
            "physics": [[*state(), cfg(), [2.1, 1.4, 1.9, 20.5, 3.1], 0.7] for _ in range(200)], "boxes": [], "shields": []}
    for _ in range(120):
        s, seq = state(), []
        for k in range(12):
            eq, a, w = r.randrange(5), r.randint(0, 30), r.randint(0, 3)
            b = a + w + r.randint(1, 50)
            seq.append([k * 9, f"a{r.randrange(3)}", [[eq, 1, a, a + w], [eq, 0, b, b + w]], s, r.random() < 0.6])
        case["boxes"].append(seq)
        case["shields"].append([[f"a{r.randrange(3)}", r.randrange(5), r.randrange(2), state()] for _ in range(20)])
    out = json.loads(subprocess.run(["node", "-e", JS % json.dumps(str(ENGINE))], input=json.dumps(case), text=True,
                                    capture_output=True, check=True, timeout=60).stdout)
    for (s, c, n), got in zip(case["margins"], out["margins"]):
        for a, b in zip(reach(s, hold(c), n), got):
            assert [min(x, 1e99) for x in a] == pytest.approx(b, abs=1e-9)
    for a, got in zip(case["physics"], out["physics"]):
        assert list(advance(*a)) == pytest.approx(got, abs=1e-12)
    granted = 0
    for seq, got in zip(case["boxes"], out["boxes"]):
        box = Interlock([0] * 5)
        for (now, agent, steps, s, wait), g in zip(seq, got):
            box.tick(now)
            d = box.request(agent, "", [Step(*x) for x in steps], s, now, wait)
            granted += d.granted
            assert g[0] == d.granted and g[1].replace(".0 ", " ") == d.reason and g[2] == box.cfg
    assert granted > 100
    for i, (seq, got) in enumerate(zip(case["shields"], out["shields"])):
        guard = PriorityShield([0] * 5) if i % 2 else Shield([0] * 5, smart=True)
        guard.locks = True
        for (agent, eq, val, s), g in zip(seq, got):
            guard.tick(s, 0)
            ok, why = guard.command(agent, eq, val, s, 0)
            assert g == [ok, why, guard.cfg]
