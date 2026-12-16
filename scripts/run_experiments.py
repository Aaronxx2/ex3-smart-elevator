"""Experiments behind docs/07_results.md.

Runs every local algorithm on several scenarios, over several seeds, and writes
the Markdown tables of docs/experiments.md:

    python scripts/run_experiments.py                     # 10 seeds
    python scripts/run_experiments.py --seeds 3 --out -   # quick run, print only

Each seed is one independent request list AND one set of random boarding
times (the seed of the contract config). "mean ± sd" is across seeds.
Statistics are over delivered passengers; undelivered ones are counted apart.

Comparisons are PAIRED: on each seed every algorithm faces the same
passengers, so we compare eta with another algorithm seed by seed (mean
difference, number of seeds won, two-sided paired t-test).
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from elevator_sim.algorithms import LOCAL_ALGORITHMS, EtaOracle, make_algorithm  # noqa: E402
from elevator_sim.config import RunConfig  # noqa: E402
from elevator_sim.contract import SimulationConfig  # noqa: E402
from elevator_sim.generator import generate_requests  # noqa: E402
from elevator_sim.simulator import simulate  # noqa: E402


def load(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def scenario(building: dict, run: dict, rate=1.0):
    run = copy.deepcopy(run)
    for p in run["traffic"]["periods"]:
        p["rate_per_minute"] *= rate
    return building, RunConfig.from_dict(run)


def run_one(building: dict, run: RunConfig, name: str, seed: int) -> dict:
    cfg = SimulationConfig.from_dict({**building, "seed": seed})
    alg = EtaOracle() if name == "eta_oracle" else make_algorithm(name)
    res = simulate(cfg, run, generate_requests(cfg, run), alg)
    done = [p for p in res.trips if p.t_drop is not None]
    j = [p.journey for p in done]
    m = res.metrics
    return {"requests": m.requests, "undelivered": m.undelivered, "re_requests": m.re_requests,
            "avg_wait": sum(p.wait for p in done) / len(done), "avg_journey": sum(j) / len(j),
            "p95_journey": m.p95_journey, "max_journey": max(j), "stops": m.stops, "floors": m.floors_travelled}


def _betacf(a, b, x):
    """Continued fraction of the incomplete beta function (Numerical Recipes)."""
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > 1e-300 else 1e-300)
    h = d
    for m in range(1, 300):
        m2 = 2 * m
        for aa in (m * (b - m) * x / ((qam + m2) * (a + m2)), -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))):
            d = 1.0 + aa * d
            d = 1.0 / (d if abs(d) > 1e-300 else 1e-300)
            c = 1.0 + aa / c if abs(1.0 + aa / c) > 1e-300 else 1e-300
            h *= d * c
        if abs(d * c - 1.0) < 1e-12:
            break
    return h


def betai(a, b, x):
    """Regularized incomplete beta I_x(a, b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lbt = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1.0 - x)
    if x < (a + 1.0) / (a + b + 2.0):
        return math.exp(lbt) * _betacf(a, b, x) / a
    return 1.0 - math.exp(lbt) * _betacf(b, a, 1.0 - x) / b


def paired(xs, ys):
    """Paired comparison of x (eta) with y: mean difference x - y, seeds where x
    is lower, two-sided p-value of the paired t-test."""
    d = [x - y for x, y in zip(xs, ys)]
    n = len(d)
    mean = statistics.mean(d)
    wins = sum(1 for v in d if v < 0)
    if n < 2:
        return mean, wins, float("nan")
    sd = statistics.stdev(d)
    if sd == 0.0:
        return mean, wins, 0.0 if mean != 0 else 1.0
    t = mean / (sd / math.sqrt(n))
    df = n - 1
    return mean, wins, betai(df / 2.0, 0.5, df / (df + t * t))


def fmt_p(p):
    return "< 0.001" if p < 0.001 else f"{p:.3f}"


def ms(values) -> str:
    return f"{statistics.mean(values):.1f} ± {statistics.stdev(values):.1f}" if len(values) > 1 else f"{values[0]:.1f}"


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=10)
    ap.add_argument("--out", default=str(ROOT / "docs" / "experiments.md"), help="'-' = stdout only")
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    office, example, run = load("config/building.json"), load("contract/example.config.json"), load("config/run.json")
    scenarios = {
        "office tower, light (x0.5)": scenario(office, run, 0.5),
        "office tower, default (x1)": scenario(office, run, 1.0),
        "office tower, busy (x1.5)": scenario(office, run, 1.5),
        "office tower, heavy (x2)": scenario(office, run, 2.0),
        "office tower, overload (x2.5)": scenario(office, run, 2.5),
        "contract example (2 cars), x0.5": scenario(example, run, 0.5),
    }
    seeds = list(range(42, 42 + args.seeds))
    names = list(LOCAL_ALGORITHMS)
    runs = {(sc, n): [run_one(b, r, n, s) for s in seeds] for sc, (b, r) in scenarios.items()
            for n in names + ["eta_oracle"]}

    lines = [f"<!-- generated by scripts/run_experiments.py --seeds {args.seeds} -->",
             f"Seeds {seeds[0]}–{seeds[-1]} ({len(seeds)} request lists and boarding-time draws per scenario). "
             "Mean ± standard deviation across seeds, in seconds. The x factors scale the call rates of "
             "config/run.json (10 / 5 / 10 calls per minute).", "",
             "### Average journey time (ASSIGN → DROPOFF), the objective", "",
             "| scenario | " + " | ".join(names) + " | eta vs eta_own | eta vs nearest_load |",
             "|---" * (len(names) + 3) + "|"]
    for sc in scenarios:
        mean = {n: statistics.mean(r["avg_journey"] for r in runs[sc, n]) for n in names}
        cells = [ms([r["avg_journey"] for r in runs[sc, n]]) for n in names]
        cells = [f"**{c}**" if n == "eta" else c for c, n in zip(cells, names)]
        vs = [f"{100 * (mean['eta'] / mean[b] - 1):+.0f} %" for b in ("eta_own", "nearest_load")]
        lines.append(f"| {sc} | " + " | ".join(cells) + " | " + " | ".join(vs) + " |")

    lines += ["", "### Paired comparison of eta with each algorithm (average journey time)", "",
              f"Difference = eta − other, mean over the {len(seeds)} seeds (negative: eta is better); "
              f"wins = seeds where eta is better; p = two-sided paired t-test. `eta_oracle` is not a "
              "contract algorithm: it computes the same cost on the simulator's real cars, so the "
              "difference with it is what the twin's approximation costs.", "",
              "| scenario | vs | difference (s) | eta wins | p |", "|---|---|---|---|---|"]
    for sc in scenarios:
        for other in ("eta_own", "nearest_load", "eta_oracle"):
            mean, wins, p = paired([r["avg_journey"] for r in runs[sc, "eta"]],
                                   [r["avg_journey"] for r in runs[sc, other]])
            lines.append(f"| {sc} | {other} | {mean:+.2f} | {wins}/{len(seeds)} | {fmt_p(p)} |")

    lines += ["", "### 95th percentile of journey time", "",
              "| scenario | " + " | ".join(names) + " |", "|---" * (len(names) + 1) + "|"]
    for sc in scenarios:
        lines.append(f"| {sc} | " + " | ".join(ms([r["p95_journey"] for r in runs[sc, n]]) for n in names) + " |")

    lines += ["", "### Details", "",
              "| scenario | algorithm | calls | re-requests (full car) | undelivered | avg wait | avg journey | p95 | "
              "max | stops | floors travelled |", "|---" * 11 + "|"]
    for sc in scenarios:
        for n in names:
            rs = runs[sc, n]
            lines.append(
                f"| {sc} | {n} | {sum(r['requests'] for r in rs)} | {sum(r['re_requests'] for r in rs)} | "
                f"{sum(r['undelivered'] for r in rs)} | {ms([r['avg_wait'] for r in rs])} | "
                f"{ms([r['avg_journey'] for r in rs])} | {ms([r['p95_journey'] for r in rs])} | "
                f"{max(r['max_journey'] for r in rs):.0f} | {statistics.mean(r['stops'] for r in rs):.0f} | "
                f"{statistics.mean(r['floors'] for r in rs):.0f} |")
    text = "\n".join(lines) + "\n"
    print(text)
    if args.out != "-":
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
