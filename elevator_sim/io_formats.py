"""CSV files of the contract (sections 11 and 12).

requests.csv : request_id,time_s,src,dst                         sorted by time_s, then request_id
output.csv   : request_id,time_s,src,dst,elevator_id,event,floor  event = ASSIGN | PICKUP | DROPOFF

UTF-8, comma separator, decimal point; times written with 2 decimals.
``metrics_from_output`` recomputes the metrics from an output file alone
(wait = PICKUP - ASSIGN, journey = DROPOFF - ASSIGN), following re-requests
(``R5-r2`` belongs to the passenger of ``R5``).
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

from .contract import ContractError, Request

REQUESTS_HEADER = ["request_id", "time_s", "src", "dst"]
OUTPUT_HEADER = ["request_id", "time_s", "src", "dst", "elevator_id", "event", "floor"]
EVENTS = ("ASSIGN", "PICKUP", "DROPOFF")


def _fmt(t: float) -> str:
    return f"{t:.2f}"


def write_requests(reqs: list[Request], path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(REQUESTS_HEADER)
        for r in reqs:
            w.writerow([r.request_id, _fmt(r.time_s), r.src, r.dst])


def _check_header(header, expected, path) -> None:
    if header != expected:
        raise ValueError(f"{path}: the header must be exactly {','.join(expected)} (got {header})")


def read_requests(path) -> list[Request]:
    path = Path(path)
    with path.open(newline="", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    if not rows:
        raise ValueError(f"{path}: empty file")
    _check_header(rows[0], REQUESTS_HEADER, path)
    reqs = []
    for n, row in enumerate(rows[1:], start=2):
        if not row:
            continue
        if len(row) != 4:
            raise ValueError(f"{path}, line {n}: expected 4 values, got {len(row)}")
        try:
            t = float(row[1])
            src, dst = int(row[2]), int(row[3])
        except ValueError:
            raise ValueError(f"{path}, line {n}: time_s must be a number and src, dst integers") from None
        try:
            reqs.append(Request.from_dict({"request_id": row[0], "time_s": t, "src": src, "dst": dst}))
        except ContractError as exc:
            raise ValueError(f"{path}, line {n}: {exc}") from None
    return reqs


def write_output(result, path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(OUTPUT_HEADER)
        for r in result.rows:
            w.writerow([r.request_id, _fmt(r.time_s), r.src, r.dst, r.elevator_id, r.event, r.floor])


def read_output(path) -> list[dict]:
    path = Path(path)
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.reader(f)
        header = next(reader, None)
        _check_header(header, OUTPUT_HEADER, path)
        out = []
        for n, row in enumerate(reader, start=2):
            if not row:
                continue
            if len(row) != 7 or row[5] not in EVENTS:
                raise ValueError(f"{path}, line {n}: malformed row {row}")
            out.append({"request_id": row[0], "time_s": float(row[1]), "src": int(row[2]), "dst": int(row[3]),
                        "elevator_id": row[4], "event": row[5], "floor": int(row[6])})
    return out


_RETRY = re.compile(r"^(.*)-r\d+$")


def metrics_from_output(rows: list[dict]) -> dict:
    """Per-passenger metrics from the output rows only."""
    first: dict[str, float] = {}
    pick: dict[str, float] = {}
    drop: dict[str, float] = {}
    for r in rows:
        rid = r["request_id"]
        m = _RETRY.match(rid)
        origin = m.group(1) if m and m.group(1) in first else rid
        if r["event"] == "ASSIGN":
            first.setdefault(origin, r["time_s"])
        elif r["event"] == "PICKUP":
            pick[origin] = r["time_s"]
        else:
            drop[origin] = r["time_s"]
    journeys = [drop[k] - first[k] for k in drop]
    waits = [pick[k] - first[k] for k in pick]
    return {
        "passengers": len(first),
        "delivered": len(drop),
        "avg_wait": sum(waits) / len(waits) if waits else 0.0,
        "avg_journey": sum(journeys) / len(journeys) if journeys else 0.0,
        "total_journey": sum(journeys),
    }
