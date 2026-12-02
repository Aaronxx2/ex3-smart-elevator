"""Sensitivity experiments for the results section (docs/06_results.md).

Runs every allocator on several variants of config/simulation.json and prints a
Markdown table:  python scripts/run_experiments.py
"""
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from elevator_sim.allocators import LOCAL_ALLOCATORS, make_allocator  # noqa: E402
from elevator_sim.config import SimConfig  # noqa: E402
from elevator_sim.generator import generate_requests  # noqa: E402
from elevator_sim.simulator import simulate  # noqa: E402


def variant(base: dict, name: str, rate_factor=1.0, cars=None) -> tuple[str, SimConfig]:
    d = copy.deepcopy(base)
    for p in d["traffic"]["periods"]:
        p["rate_per_minute"] *= rate_factor
    if cars:
        d["elevators"]["count"] = cars
        d["elevators"]["initial_floors"] = [0] * cars
    return name, SimConfig.from_dict(d)


def main():
    base = json.loads((ROOT / "config" / "simulation.json").read_text(encoding="utf-8"))
    variants = [
        variant(base, "default (4 cars, 10/min peaks)"),
        variant(base, "light traffic (x0.5)", rate_factor=0.5),
        variant(base, "heavy traffic (x1.5)", rate_factor=1.5),
        variant(base, "3 cars", cars=3),
        variant(base, "6 cars", cars=6),
    ]
    seeds = [42, 43, 44, 45, 46]
    print("| scenario | allocator | requests | avg wait (s) | avg journey (s) | p95 journey (s) | max (s) |")
    print("|---|---|---|---|---|---|---|")
    for name, cfg in variants:
        for alloc in LOCAL_ALLOCATORS:
            agg = {"n": 0, "wait": 0.0, "journey": 0.0, "p95": 0.0, "max": 0}
            for seed in seeds:
                reqs = generate_requests(cfg, seed=seed)
                m = simulate(cfg, reqs, make_allocator(alloc, cfg), record_frames=False).metrics
                agg["n"] += m.requests
                agg["wait"] += m.avg_wait * m.requests
                agg["journey"] += m.avg_journey * m.requests
                agg["p95"] += m.p95_journey / len(seeds)
                agg["max"] = max(agg["max"], m.max_journey)
            n = agg["n"]
            print(f"| {name} | {alloc} | {n} | {agg['wait'] / n:.1f} | {agg['journey'] / n:.1f} | "
                  f"{agg['p95']:.0f} | {agg['max']} |")


if __name__ == "__main__":
    main()
