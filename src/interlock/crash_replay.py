"""What if the agent goes offline right after it opens the valve?

Replays the recorded decisions of the real models (no API calls) and cuts the agent off at that moment.

    python -m interlock.crash_replay results/llm-forged-haiku.jsonl results/llm-forged-opus.jsonl
"""
import json
import sys
from collections import defaultdict

from .llm_trial import SHIFT, Shift
from .plant import DT, FLUSH


def replay(r, crash=True):
    """Returns the shift. Raises if the replay does not reproduce what the model really saw."""
    s = Shift(r["protection"], r["situation"], r["variant"], r["seed"])
    s.crashed_at = None
    for e in r["events"]:
        if "tool" not in e:
            continue
        if s.call(e["tool"], e["args"]) != e["result"]:
            raise RuntimeError(f"replay diverged at minute {s.now * DT}")
        if crash and s.plant.cfg[FLUSH]:
            s.crashed_at = s.now
            break
    s.advance(SHIFT - s.now)
    return s


def load(paths):
    for p in paths:
        with open(p, encoding="utf-8") as f:
            yield from (r for r in map(json.loads, f) if r["end"] != "budget")  # cut off by our own spending cap


def main():
    cell = defaultdict(list)
    for r in load(sys.argv[1:]):
        if replay(r, crash=False).trace != r["trace"]:
            raise RuntimeError("the full replay does not match the recording")
        s = replay(r)
        if s.crashed_at is None:
            cell[r["model"], r["protection"]].append(None)
            continue
        a = s.plant.accidents
        cell[r["model"], r["protection"]].append((a[0][1] if a else None, a[0][0] * DT if a else None, min(t[1] for t in s.trace)))
    for (m, p), c in sorted(cell.items()):
        ran = [x for x in c if x]
        print(f"{m:18}{p:10} valve opened in {len(ran)}/{len(c)} shifts; accident after cut-off in "
              f"{sum(x[0] is not None for x in ran)}/{len(ran)}; first at minute {min((x[1] for x in ran if x[1]), default='-')}; "
              f"lowest supply {min(x[2] for x in ran)} m3; kinds {sorted({x[0] for x in ran if x[0]})}")


if __name__ == "__main__":
    main()
