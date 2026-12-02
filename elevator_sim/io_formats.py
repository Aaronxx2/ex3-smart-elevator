"""CSV formats.

Request list (input)      : id,time,src,target
Allocation output         : id,time,src,target,elevator,type,boarded,alighted
  type = CALL -> one line per request, with the allocated elevator
  type = STOP -> one line per stop; src = target = stop floor, ``id`` empty,
                 ``boarded`` / ``alighted`` = ';'-separated request ids
Both files share their first four columns, so the output is "the request list
plus the allocation plus one line per stop", as asked in the assignment.
"""
from __future__ import annotations

import csv
from pathlib import Path

from .model import Request

REQUEST_HEADER = ["id", "time", "src", "target"]
OUTPUT_HEADER = REQUEST_HEADER + ["elevator", "type", "boarded", "alighted"]


def write_requests(requests: list[Request], path: str | Path) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(REQUEST_HEADER)
        for r in requests:
            w.writerow([r.id, r.time, r.src, r.dst])


def read_requests(path: str | Path) -> list[Request]:
    """Read a request list. Raises ValueError naming the problem (missing
    column, non-integer value with its line number)."""
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        missing = [c for c in REQUEST_HEADER[1:] if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"{path}: missing column(s) {missing}; expected header {','.join(REQUEST_HEADER)}")
        rows = list(reader)
    reqs = []
    for i, row in enumerate(rows):
        line = i + 2   # 1-based, after the header
        try:
            rid = int(row["id"]) if row.get("id") not in (None, "") else i
            reqs.append(Request(rid, int(row["time"]), int(row["src"]), int(row["target"])))
        except (TypeError, ValueError):
            raise ValueError(f"{path}, line {line}: expected integers, got {dict(row)}") from None
    reqs.sort(key=lambda r: (r.time, r.id))
    return reqs


def write_output(result, path: str | Path) -> None:
    """Merge CALL and STOP lines in chronological order (CALL first within a tick)."""
    rows = []
    for p in result.passengers:
        rows.append((p.time, 0, [p.id, p.time, p.src, p.dst, p.elevator, "CALL", "", ""]))
    for s in result.stops:
        rows.append((s.time, 1, ["", s.time, s.floor, s.floor, s.elevator, "STOP",
                                 ";".join(map(str, s.boarded)), ";".join(map(str, s.alighted))]))
    rows.sort(key=lambda x: (x[0], x[1]))
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(OUTPUT_HEADER)
        for _, _, row in rows:
            w.writerow(row)


def read_output(path: str | Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))
