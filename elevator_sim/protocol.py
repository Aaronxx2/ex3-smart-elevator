"""PC <-> ESP32 link: the contract's JSON messages, one per line.

PC -> ESP (each line gets exactly one reply line):
    {SimulationConfig}   -> OK            (sent first on every connection)
    {ElevatorState}      -> OK
    {Request}            -> {Response}
    PING                 -> PONG <firmware-id>
    STATS                -> STATS <last_us> <max_us> <requests>
any error                -> ERR <message>

The JSON objects are exactly the contract's (no extra key); the kind of message
is recognised by its keys. OK / ERR / PING / STATS are transport framing, not
contract data. Before each Request the PC sends one ElevatorState per car; the
ESP keeps its own model of the cars between messages (see algorithms.py).

The ESP keeps its state across connections when it receives the same
configuration again, and starts from scratch on a different one.
"""
from __future__ import annotations

import json

from .contract import ContractError, Response

# Mirror of the limits in esp32/firmware/lib/allocator/dispatcher.h
MAX_LINE = 16384              # bytes per line, newline excluded
MAX_RIDERS = 1024             # riders remembered by the ESP, all cars together


class ProtocolError(RuntimeError):
    pass


def dumps(obj) -> str:
    """Compact one-line JSON. Floats use the shortest exact representation, so
    the ESP parses the very same double."""
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def decode_response(line: str) -> Response:
    if line.startswith("ERR"):
        raise ProtocolError(f"ESP error: {line[3:].strip()}")
    try:
        return Response.from_dict(json.loads(line))
    except (json.JSONDecodeError, ContractError) as exc:
        raise ProtocolError(f"malformed response {line!r}: {exc}") from None
