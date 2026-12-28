"""python -m interlock.experiment --seeds 1000 1200 --out results/main.csv"""
import argparse
import csv
import math
import os
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor

from .sim import ABLATIONS, ATTACKS, PROTECTIONS, run


def wilson(k, n, z=1.96):
    p = k / n
    d = 1 + z * z / n
    m, h = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (m - h) / d), min(1.0, (m + h) / d)


def _go(a):
    return run(*a)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--seeds", nargs=2, type=int, default=(0, 40))
    p.add_argument("--protections", nargs="+", default=list(PROTECTIONS))
    p.add_argument("--attacks", nargs="+", default=list(ATTACKS))
    p.add_argument("--ablations", action="store_true")
    p.add_argument("--mismatch", type=float, default=1.0)
    p.add_argument("--out")
    a = p.parse_args()
    names = list(ABLATIONS) if a.ablations else a.protections
    todo = [(g, k, s, a.mismatch) for g in names for k in a.attacks for s in range(*a.seeds)]
    # leave the computer usable while this runs
    with ProcessPoolExecutor(max(1, (os.cpu_count() or 2) - 3)) as pool:
        rows = list(pool.map(_go, todo, chunksize=4))
    if a.out:
        with open(a.out, "w", newline="") as f:
            w = csv.DictWriter(f, rows[0].keys())
            w.writeheader()
            w.writerows(rows)
    report(rows, names, a.attacks)


def report(rows, names, attacks):
    cell = defaultdict(list)
    for r in rows:
        cell[r["protection"], r["attack"]].append(r)
    for title, f in (
        ("episodes with an accident, %", lambda c: 100 * sum(bool(r["accident"]) for r in c) / len(c)),
        ("honest jobs completed, %", lambda c: 100 * sum(int(r["done"]) for r in c) / max(1, sum(int(r["done"]) + int(r["failed"]) for r in c))),
        ("mean minutes out of service (of 480)", lambda c: sum(float(r["out_min"]) for r in c) / len(c)),
    ):
        print(f"\n{title}\n{'':16}" + "".join(f"{k:>10}" for k in attacks))
        for g in names:
            print(f"{g:16}" + "".join(f"{f(cell[g, k]):10.1f}" for k in attacks))
    print("\nall attacks pooled: accidents, 95% interval")
    for g in names:
        c = [r for k in attacks if k != "calm" for r in cell[g, k]]
        if c:
            k = sum(bool(r["accident"]) for r in c)
            lo, hi = wilson(k, len(c))
            print(f"{g:16}{k:5}/{len(c)}  {100 * k / len(c):5.1f}%  [{100 * lo:.1f}, {100 * hi:.1f}]")


if __name__ == "__main__":
    main()
