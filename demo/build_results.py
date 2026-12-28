"""Turns results/main.csv into demo/results.js. Run from the project folder."""
import csv
import json
import pathlib
from collections import defaultdict

ROOT = pathlib.Path(__file__).parents[1]
NAMES = {"none": "No protection", "rules": "Fixed limits", "twin-5": "Check each command", "shield": "Shield",
         "smart-shield": "Smart shield", "locked-shield": "Smart shield, locks", "priority-shield": "Best shield", "interlock": "Interlock"}
cell = defaultdict(list)
for r in csv.DictReader(open(ROOT / "results" / "main.csv")):
    if r["attack"] != "calm":
        cell[r["protection"]].append(r)
rows = []
for key, name in NAMES.items():
    c = cell[key]
    done, failed = sum(int(r["done"]) for r in c), sum(int(r["failed"]) for r in c)
    rows.append({"name": name, "accidents": round(100 * sum(bool(r["accident"]) for r in c) / len(c), 1),
                 "jobs": round(100 * done / (done + failed), 1)})
n = len(cell["interlock"])
hits = {k: sum(bool(r["accident"]) for r in c) for k, c in cell.items()}
if hits["interlock"] == hits["priority-shield"]:
    verdict = (f"Interlock and the best shield tied at {hits['interlock']} accidents. In this plant, a well-designed "
               "shield is as safe as reserving routes. The simpler protections were not.")
else:
    verdict = f"Interlock had {hits['interlock']} accidents. The best shield had {hits['priority-shield']}."
data = {"rows": rows, "lead": f"{n:,} attacked eight-hour shifts per protection. {verdict}",
        "source": f"Simulation, {len({r['attack'] for r in cell['interlock']})} kinds of attack, 200 seeds never used "
                  "during development. A check that assumes each command lasts 30 minutes was also tested. It refused "
                  "so much normal work that the town ran dry, so it is left out here."}
(ROOT / "demo" / "results.js").write_text("const RESULTS = " + json.dumps(data, indent=1) + ";\n", encoding="utf-8")
print(json.dumps(data, indent=1))
