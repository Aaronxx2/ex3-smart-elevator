"""PC <-> ESP32 line protocol (ASCII, one message per line, whitespace separated).

PC -> ESP
    PING
    ALLOC <rid> <src> <dst> <floor_travel_time> <stop_time> <max_ticks> <n_elev>
          { <eid> <floor> <dir> <moving_left> <door_left> <capacity> <n_pass>
            { <pid> <src> <dst> <onboard 0|1> } * n_pass } * n_elev
ESP -> PC
    PONG <firmware-id>
    ASSIGN <rid> <eid> <cost> <compute_us>
    ERR <message>

The ESP is stateless: every ALLOC carries a full snapshot of the cars, so a
lost/duplicated message can never desynchronise the two sides. For each car the
passengers on board are sent first, then the waiting ones in FIFO (allocation)
order, which is the boarding order used by ``Elevator``. They must NOT be
re-sorted by id: ids are not guaranteed to follow call order.
"""
from __future__ import annotations


# Mirror of the limits in esp32/firmware/lib/allocator/allocator.h. The ESP
# rejects any ALLOC beyond them with ERR.
MAX_CARS = 16
MAX_FLOOR = 999
MAX_CAPACITY = 255
MAX_PHASE_TICKS = 3600
MAX_TICKS = 1_000_000
MAX_PASSENGERS = 512          # people on board + waiting, all cars, per message
MAX_LINE = 16384              # bytes, newline excluded


class ProtocolError(RuntimeError):
    pass


class SnapshotTooLarge(ProtocolError):
    """The current building state does not fit in one ESP message."""


def check_limits(elevators, line: str) -> None:
    """Raise SnapshotTooLarge if the ESP would reject this snapshot. Only the
    traffic-dependent limits can fail here; the static ones (cars, floors,
    capacity, timings) are guaranteed by the config validation."""
    people = sum(len(e.onboard) + len(e.waiting) for e in elevators)
    if people > MAX_PASSENGERS:
        raise SnapshotTooLarge(f"{people} passengers in the system, ESP limit is {MAX_PASSENGERS}")
    if len(line) > MAX_LINE:
        raise SnapshotTooLarge(f"message of {len(line)} bytes, ESP limit is {MAX_LINE}")


def encode_alloc(request, elevators, floor_travel_time: int, stop_time: int,
                 max_ticks: int) -> str:
    parts = ["ALLOC", request.id, request.src, request.dst, floor_travel_time, stop_time,
             max_ticks, len(elevators)]
    for e in elevators:
        passengers = [(p, 1) for p in e.onboard] + [(p, 0) for p in e.waiting]
        parts += [e.id, e.floor, e.dir, e.moving_left, e.door_left, e.capacity, len(passengers)]
        for p, onboard in passengers:
            parts += [p.id, p.src, p.dst, onboard]
    return " ".join(str(x) for x in parts)


def decode_assign(line: str) -> tuple[int, int, int]:
    tok = line.split()
    if not tok:
        raise ProtocolError("empty reply")
    if tok[0] == "ERR":
        raise ProtocolError("ESP error: " + " ".join(tok[1:]))
    if tok[0] != "ASSIGN" or len(tok) < 4:
        raise ProtocolError(f"unexpected reply: {line!r}")
    try:
        return int(tok[1]), int(tok[2]), int(tok[3])
    except ValueError:
        # must stay a ProtocolError: RemoteAllocator only falls back on those
        raise ProtocolError(f"non-integer field in reply: {line!r}") from None
