"""Command line entry point:  python -m elevator_sim <command> ...

  generate  --config C --out data/requests.csv
  simulate  --config C --requests R [--allocator NAME] --out O [--gui]
  compare   --config C --requests R [--out-dir output] [--remote]
  gui       --config C --requests R [--allocator NAME]

NAME is one of round_robin, nearest, nearest_load, eta_own, eta, remote
(default: simulation.allocator in the JSON). Errors print "error: ..." and exit 2.
  ping      --config C                       (checks the ESP32 / emulator link)

ESP link: WiFi/TCP by default (--host/--port), or the board's USB cable with
--serial COM5 (esp.transport / esp.serial_port in the JSON).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .allocators import ALLOCATOR_NAMES, LOCAL_ALLOCATORS, make_allocator
from .config import ConfigError, SimConfig
from .protocol import ProtocolError
from .simulator import AllocationError
from .generator import generate_requests
from .io_formats import read_requests, write_output, write_requests
from .simulator import simulate

DEFAULT_CONFIG = "config/simulation.json"
DEFAULT_REQUESTS = "data/requests.csv"


def _load(args) -> SimConfig:
    cfg = SimConfig.load(args.config)
    if getattr(args, "host", None):
        cfg.esp.host = args.host
        cfg.esp.transport = "tcp"
    if getattr(args, "port", None):
        cfg.esp.port = args.port
    if getattr(args, "serial", None):
        cfg.esp.transport = "serial"
        cfg.esp.serial_port = args.serial
    cfg.validate()
    return cfg


def _requests(args, cfg):
    path = Path(args.requests)
    if not path.exists():
        print(f"{path} not found -> generating it from {args.config}")
        write_requests(generate_requests(cfg), path)
    return read_requests(path)


def _print_metrics(m) -> None:
    print(f"  allocator          : {m.allocator}")
    print(f"  requests delivered : {m.delivered}/{m.requests}")
    print(f"  avg wait  (s)      : {m.avg_wait}")
    print(f"  avg journey (s)    : {m.avg_journey}   <- objective / request")
    print(f"  p95 / max journey  : {m.p95_journey} / {m.max_journey}")
    print(f"  total journey (s)  : {m.total_journey}")
    print(f"  stops / floors     : {m.total_stops} / {m.floors_travelled}")
    print(f"  alloc time (ms/req): {m.allocation_ms_avg}")
    if m.undelivered:
        print(f"  WARNING: {m.undelivered} request(s) not delivered before max_drain_time; "
              f"averages exclude them")
    if m.allocator_stats:
        print(f"  allocator stats    : {m.allocator_stats}")
    if m.allocator_stats.get("fallbacks"):
        print(f"  WARNING: {m.allocator_stats['fallbacks']} call(s) were decided locally because "
              f"the ESP was unreachable or answered badly")
    if m.allocator_stats.get("over_limit"):
        print(f"  WARNING: {m.allocator_stats['over_limit']} call(s) were decided locally because the "
              f"building held more people than one ESP message can carry")
    if m.allocator_stats.get("infeasible_decisions"):
        print("  WARNING: some costs hit max_prediction_ticks; increase it")


def cmd_generate(args) -> None:
    cfg = _load(args)
    reqs = generate_requests(cfg, args.seed)
    write_requests(reqs, args.out)
    print(f"wrote {len(reqs)} requests to {args.out}")


def cmd_simulate(args) -> None:
    cfg = _load(args)
    reqs = _requests(args, cfg)
    name = args.allocator or cfg.simulation.allocator
    alloc = make_allocator(name, cfg)
    try:
        res = simulate(cfg, reqs, alloc, record_frames=args.gui)
    finally:
        alloc.close()
    out = args.out or f"output/allocation_{name}.csv"
    write_output(res, out)
    print(f"wrote {out}")
    _print_metrics(res.metrics)
    if args.gui:
        from .gui import run_gui
        run_gui(cfg, res)


def cmd_compare(args) -> None:
    cfg = _load(args)
    reqs = _requests(args, cfg)
    names = list(LOCAL_ALLOCATORS) + (["remote"] if args.remote else [])
    cfg.esp.fallback = cfg.esp.fallback and not args.remote  # a comparison must not hide ESP failures
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for name in names:
        alloc = make_allocator(name, cfg)
        try:
            res = simulate(cfg, reqs, alloc, record_frames=False)
        finally:
            alloc.close()
        write_output(res, out_dir / f"allocation_{name}.csv")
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
    names = [r["allocator"] for r in rows]
    fig, axes = plt.subplots(1, 3, figsize=(12, 4))
    for ax, key, title in zip(axes, ["avg_wait", "avg_journey", "p95_journey"],
                              ["Average wait (s)", "Average journey (s)", "95th pct journey (s)"]):
        vals = [r[key] for r in rows]
        colors = {"eta": "#2f80ed", "remote": "#27ae60", "eta_own": "#9cc3f5"}
        bars = ax.bar(names, vals, color=[colors.get(n, "#9aa5b1") for n in names])
        ax.tick_params(axis="x", labelrotation=30)
        ax.set_title(title)
        ax.spines[["top", "right"]].set_visible(False)
        for b, v in zip(bars, vals):
            ax.text(b.get_x() + b.get_width() / 2, b.get_height(), f"{v:.0f}",
                    ha="center", va="bottom", fontsize=9)
    fig.suptitle("Allocation methods on the same request list (lower is better)")
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)


def cmd_gui(args) -> None:
    cfg = _load(args)
    reqs = _requests(args, cfg)
    alloc = make_allocator(args.allocator or cfg.simulation.allocator, cfg)
    try:
        res = simulate(cfg, reqs, alloc, record_frames=True)
    finally:
        alloc.close()
    from .gui import run_gui
    run_gui(cfg, res)


def cmd_ping(args) -> None:
    cfg = _load(args)
    alloc = make_allocator("remote", cfg)
    try:
        print(alloc.ping())
    finally:
        alloc.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="elevator_sim", description="Smart elevator simulator")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p, requests=True):
        p.add_argument("--config", default=DEFAULT_CONFIG)
        if requests:
            p.add_argument("--requests", default=DEFAULT_REQUESTS)
        p.add_argument("--host", help="ESP32 / emulator host (overrides the JSON)")
        p.add_argument("--port", type=int, help="ESP32 / emulator port (overrides the JSON)")
        p.add_argument("--serial", metavar="COMx", help="talk to the ESP32 over its USB serial port instead of WiFi")

    p = sub.add_parser("generate", help="generate a time-based request list")
    common(p, requests=False)
    p.add_argument("--out", default=DEFAULT_REQUESTS)
    p.add_argument("--seed", type=int, default=None)
    p.set_defaults(func=cmd_generate)

    p = sub.add_parser("simulate", help="run one allocator")
    common(p)
    p.add_argument("--allocator", choices=ALLOCATOR_NAMES)
    p.add_argument("--out")
    p.add_argument("--gui", action="store_true")
    p.set_defaults(func=cmd_simulate)

    p = sub.add_parser("compare", help="run every allocator on the same requests")
    common(p)
    p.add_argument("--out-dir", default="output")
    p.add_argument("--remote", action="store_true", help="also run the ESP32/emulator allocator")
    p.set_defaults(func=cmd_compare)

    p = sub.add_parser("gui", help="simulate and open the animated view")
    common(p)
    p.add_argument("--allocator", choices=ALLOCATOR_NAMES)
    p.set_defaults(func=cmd_gui)

    p = sub.add_parser("ping", help="check the link with the ESP32 / emulator")
    common(p, requests=False)
    p.set_defaults(func=cmd_ping)

    args = ap.parse_args(argv)
    try:
        args.func(args)
    except (ConfigError, ValueError, ProtocolError, AllocationError, OSError) as exc:
        # OSError covers missing files and every network failure (ConnectionError...)
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
