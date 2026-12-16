"""Command line entry point:  python -m elevator_sim <command> ...

  generate  [--seed N] [--out data/requests.csv]       time-based request list
  simulate  [--algorithm NAME] [--out O] [--gui]       run one algorithm
  compare   [--remote] [--out-dir output]              run every algorithm on the same list
  gui       [--algorithm NAME]                         simulate and open the animated view
  validate  [--requests R] [--output O]                check files against the contract
  ping                                                 check the ESP32 / emulator link

Common options: --config (contract file, default config/building.json),
--run (run settings, default config/run.json), --requests (default
data/requests.csv, generated only if that default file is missing: a
--requests path that does not exist is an error).
NAME: round_robin, nearest, nearest_load, eta_own, eta, remote.
ESP link: WiFi/TCP (--host/--port) or the board's USB cable (--serial COM5).
Errors print "error: ..." and exit with code 2.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .algorithms import ALGORITHM_NAMES, LOCAL_ALGORITHMS, make_algorithm
from .config import RunConfig
from .contract import ContractError, SimulationConfig
from .generator import generate_requests
from .io_formats import metrics_from_output, read_output, read_requests, write_output, write_requests
from .protocol import ProtocolError
from .simulator import AllocationError, simulate

DEFAULT_CONFIG = "config/building.json"
DEFAULT_RUN = "config/run.json"
DEFAULT_REQUESTS = "data/requests.csv"


def _load(args):
    cfg = SimulationConfig.load(args.config)
    run = RunConfig.load(args.run)
    esp = run.esp
    if getattr(args, "host", None):
        esp.host, esp.transport = args.host, "tcp"
    if getattr(args, "port", None):
        esp.port = args.port
    if getattr(args, "serial", None):
        esp.transport, esp.serial_port = "serial", args.serial
    run.validate()
    return cfg, run


def _requests(args, cfg, run):
    if args.requests is not None:                   # given explicitly: must exist (a typo is an error)
        path = Path(args.requests)
        if not path.is_file():
            raise FileNotFoundError(f"requests file {path} not found (run 'generate --out {path}' first)")
        return read_requests(path)
    path = Path(DEFAULT_REQUESTS)
    if not path.exists():
        print(f"{path} not found -> generating it from {args.config} and {args.run}")
        write_requests(generate_requests(cfg, run), path)
    return read_requests(path)


def _print_metrics(m) -> None:
    print(f"  algorithm          : {m.algorithm}")
    print(f"  passengers arrived : {m.delivered}/{m.requests}")
    print(f"  avg wait (s)       : {m.avg_wait}")
    print(f"  avg journey (s)    : {m.avg_journey}   <- objective (DROPOFF - ASSIGN)")
    print(f"  p95 / max journey  : {m.p95_journey} / {m.max_journey}")
    print(f"  total journey (s)  : {m.total_journey}")
    print(f"  re-requests (full) : {m.re_requests}")
    print(f"  stops / floors     : {m.stops} / {m.floors_travelled}")
    print(f"  decision (ms/call) : {m.decision_ms_avg}")
    st = m.algorithm_stats
    if st:
        print(f"  algorithm stats    : {st}")
    if m.undelivered:
        print(f"  WARNING: {m.undelivered} passenger(s) not delivered within max_drain_s; averages exclude them")
    if st.get("fallbacks"):
        print(f"  WARNING: {st['fallbacks']} call(s) decided locally (ESP unreachable or bad answer)")
    if st.get("over_limit"):
        print(f"  WARNING: {st['over_limit']} call(s) decided locally (over the ESP limits)")
    if st.get("infeasible_decisions"):
        print("  WARNING: some predictions did not finish within the horizon")


def _run_one(cfg, run, reqs, name, record_frames=False):
    alg = make_algorithm(name, run)
    try:
        return simulate(cfg, run, reqs, alg, record_frames)
    finally:
        alg.close()


def cmd_generate(args) -> None:
    cfg, run = _load(args)
    reqs = generate_requests(cfg, run, args.seed)
    write_requests(reqs, args.out)
    print(f"wrote {len(reqs)} requests to {args.out}")


def cmd_simulate(args) -> None:
    cfg, run = _load(args)
    reqs = _requests(args, cfg, run)
    name = args.algorithm or run.simulation.algorithm
    res = _run_one(cfg, run, reqs, name, record_frames=args.gui)
    out = args.out or f"output/output_{name}.csv"
    write_output(res, out)
    print(f"wrote {out}")
    _print_metrics(res.metrics)
    if args.gui:
        from .gui import run_gui
        run_gui(cfg, res)


def cmd_compare(args) -> None:
    cfg, run = _load(args)
    reqs = _requests(args, cfg, run)
    names = list(LOCAL_ALGORITHMS) + (["remote"] if args.remote else [])
    if args.remote:
        run.esp.fallback = False          # a comparison must not hide ESP failures
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for name in names:
        res = _run_one(cfg, run, reqs, name)
        write_output(res, out_dir / f"output_{name}.csv")
        rows.append(res.metrics.as_dict())
        print(f"\n== {name}")
        _print_metrics(res.metrics)
    (out_dir / "comparison.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    _plot(rows, out_dir / "comparison.png")
    print(f"\nwrote {out_dir / 'comparison.json'} and {out_dir / 'comparison.png'}")


def _plot(rows, path) -> None:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib not installed -> skipping the chart")
        return
    names = [r["algorithm"] for r in rows]
    fig, axes = plt.subplots(1, 3, figsize=(12, 4))
    colors = {"eta": "#2f80ed", "remote": "#27ae60", "eta_own": "#9cc3f5"}
    for ax, key, title in zip(axes, ["avg_wait", "avg_journey", "p95_journey"],
                              ["Average wait (s)", "Average journey (s)", "95th pct journey (s)"]):
        vals = [r[key] for r in rows]
        bars = ax.bar(names, vals, color=[colors.get(n, "#9aa5b1") for n in names])
        ax.tick_params(axis="x", labelrotation=30)
        ax.set_title(title)
        ax.spines[["top", "right"]].set_visible(False)
        for b, v in zip(bars, vals):
            ax.text(b.get_x() + b.get_width() / 2, b.get_height(), f"{v:.0f}", ha="center", va="bottom", fontsize=9)
    fig.suptitle("Algorithms on the same request list (lower is better)")
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)


def cmd_gui(args) -> None:
    cfg, run = _load(args)
    reqs = _requests(args, cfg, run)
    res = _run_one(cfg, run, reqs, args.algorithm or run.simulation.algorithm, record_frames=True)
    from .gui import run_gui
    run_gui(cfg, res)


def cmd_validate(args) -> None:
    cfg = SimulationConfig.load(args.config)
    print(f"{args.config}: valid contract config ({cfg.building.name}, "
          f"{len(cfg.building.elevators)} elevators, floors {cfg.building.floors.lowest}..{cfg.building.floors.highest})")
    if args.requests:
        if not Path(args.requests).is_file():
            raise FileNotFoundError(f"requests file {args.requests} not found")
        reqs = read_requests(args.requests)
        for i, r in enumerate(reqs):
            cfg.check_request(r)
            if i and (r.time_s, r.request_id) < (reqs[i - 1].time_s, reqs[i - 1].request_id):
                raise ValueError(f"{args.requests}: not sorted by time_s then request_id at {r.request_id}")
        print(f"{args.requests}: {len(reqs)} valid requests")
    if args.output:
        m = metrics_from_output(read_output(args.output))
        print(f"{args.output}: {m['delivered']}/{m['passengers']} passengers delivered, "
              f"avg wait {m['avg_wait']:.2f} s, avg journey {m['avg_journey']:.2f} s")


def cmd_ping(args) -> None:
    _, run = _load(args)
    alg = make_algorithm("remote", run)
    try:
        print(alg.ping())
    finally:
        alg.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="elevator_sim", description="Smart elevator simulator (Ex3)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p, requests=True):
        p.add_argument("--config", default=DEFAULT_CONFIG, help="contract config (seed + building)")
        p.add_argument("--run", default=DEFAULT_RUN, help="run settings (traffic, algorithm, ESP link)")
        if requests:
            p.add_argument("--requests", default=None,
                           help=f"request list (default {DEFAULT_REQUESTS}, generated if that file is missing)")
        p.add_argument("--host", help="ESP32 / emulator host (overrides the run config)")
        p.add_argument("--port", type=int, help="ESP32 / emulator port")
        p.add_argument("--serial", metavar="COMx", help="talk to the ESP32 over its USB serial port")

    p = sub.add_parser("generate", help="generate a time-based request list")
    common(p, requests=False)
    p.add_argument("--out", default=DEFAULT_REQUESTS)
    p.add_argument("--seed", type=int, default=None, help="default: the config seed")
    p.set_defaults(func=cmd_generate)

    p = sub.add_parser("simulate", help="run one algorithm")
    common(p)
    p.add_argument("--algorithm", choices=ALGORITHM_NAMES)
    p.add_argument("--out")
    p.add_argument("--gui", action="store_true")
    p.set_defaults(func=cmd_simulate)

    p = sub.add_parser("compare", help="run every algorithm on the same requests")
    common(p)
    p.add_argument("--out-dir", default="output")
    p.add_argument("--remote", action="store_true", help="also run the ESP32 / emulator")
    p.set_defaults(func=cmd_compare)

    p = sub.add_parser("gui", help="simulate and open the animated view")
    common(p)
    p.add_argument("--algorithm", choices=ALGORITHM_NAMES)
    p.set_defaults(func=cmd_gui)

    p = sub.add_parser("validate", help="check a config, request list or output file against the contract")
    p.add_argument("--config", default=DEFAULT_CONFIG)
    p.add_argument("--requests", default=None)
    p.add_argument("--output", default=None)
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("ping", help="check the link with the ESP32 / emulator")
    common(p, requests=False)
    p.set_defaults(func=cmd_ping)

    args = ap.parse_args(argv)
    try:
        args.func(args)
    except (ContractError, ValueError, ProtocolError, AllocationError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
