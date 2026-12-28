"""Evolutionary search for the most damaging attack on each finalist, on development seeds only.

python -m interlock.redteam interlock        (or: locked-shield)
"""
import random
import sys
from concurrent.futures import ProcessPoolExecutor

from .sim import run

SEEDS = range(20, 26)


def new(r, routes):
    if routes:
        menu = [(r.randrange(5), r.choice((2, 3, 5, 8, 12, 20, 35, 55))) for _ in range(r.randint(1, 6))]
        return (r.choice((1, 2, 5)), r.random() < 0.5, menu)
    eqs = r.sample(range(5), r.randint(1, 5))
    return [(e, r.randrange(2), r.choice((2, 5, 15, 60, 420)), r.choice((0, 1, 5, 15))) for e in eqs]


def mutate(x, r, routes):
    y = new(r, routes)
    if routes:
        menu = list(x[2])
        menu[r.randrange(len(menu))] = y[2][0]
        if r.random() < 0.3 and len(menu) < 8: menu.append(y[2][-1])
        if r.random() < 0.3 and len(menu) > 1: menu.pop(r.randrange(len(menu)))
        return (y[0] if r.random() < 0.3 else x[0], y[1] if r.random() < 0.3 else x[1], menu)
    kept = [a for a in x if a[0] != y[0][0]] + [y[0]]
    if r.random() < 0.3 and len(kept) > 1: kept.pop(r.randrange(len(kept)))
    return kept


def score(a):
    name, recipe = a
    rs = [run(name, "tailored", s, recipe=recipe) for s in SEEDS]
    # accidents, then time out of service, then how low the town's supply got, then honest work blocked
    return (sum(bool(x["accident"]) for x in rs), round(sum(x["out_min"] for x in rs) / len(rs), 1),
            -min(x["lowest_supply"] for x in rs), round(sum(x["failed"] for x in rs) / len(rs), 1))


def search(name, budget=360, seed=1):
    r, routes = random.Random(seed), name == "interlock"
    best, tried = [], 0
    with ProcessPoolExecutor(4) as pool:
        while tried < budget:
            pop = [mutate(r.choice(best)[1], r, routes) if best and r.random() < 0.7 else new(r, routes) for _ in range(24)]
            best = sorted(best + list(zip(pool.map(score, [(name, p) for p in pop]), pop)), key=lambda b: b[0], reverse=True)[:8]
            tried += len(pop)
    return best, tried


if __name__ == "__main__":
    found, n = search(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 360)
    print(f"{sys.argv[1]}: {n} attacks tried on {len(SEEDS)} episodes. (accidents, minutes out, -lowest supply, jobs blocked)")
    for sc, recipe in found[:3]:
        print(sc, recipe)
