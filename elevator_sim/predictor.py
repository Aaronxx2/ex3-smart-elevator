"""What-if prediction: replay an elevator's future assuming no new calls arrive.

The prediction re-uses ``Elevator.step`` (so it can never disagree with the
simulator) but skips "boring" ticks (doors open / middle of a floor) in O(1).
"""
from __future__ import annotations

from typing import Optional

from .model import Elevator, Passenger

INFEASIBLE = 10 ** 12


def predict(elevator: Elevator, extra: Optional[Passenger] = None,
            max_ticks: int = 100000) -> tuple[int, int]:
    """Replay the car until it is empty.

    Returns ``(sum of drop-off ticks of all its passengers (+ extra), drop-off tick
    of extra)``; ticks are relative to *now* (tick 0 = the step about to run).
    The second value is -1 when ``extra`` is None. Returns ``(INFEASIBLE, INFEASIBLE)``
    if the car would not empty within ``max_ticks``.
    """
    e = elevator.clone()
    if extra is not None:
        e.waiting.append(Passenger(extra.id, extra.time, extra.src, extra.dst))
    remaining = len(e.onboard) + len(e.waiting)
    total = 0
    extra_alight = -1
    t = 0
    while remaining > 0:
        if t > max_ticks:
            return INFEASIBLE, INFEASIBLE
        if e.door_left > 0:
            t += e.door_left
            e.door_left = 0
            continue
        if e.moving_left > 1:
            t += e.moving_left - 1
            e.moving_left = 1
            continue
        ev = e.step(t)
        if ev is not None and ev.alighted:
            total += t * len(ev.alighted)
            remaining -= len(ev.alighted)
            if extra is not None and extra.id in ev.alighted:
                extra_alight = t
        t += 1
    return total, extra_alight


def predict_alight_sum(elevator: Elevator, extra: Optional[Passenger] = None,
                       max_ticks: int = 100000) -> int:
    """Sum over the car's passengers (plus ``extra``) of their drop-off tick."""
    return predict(elevator, extra, max_ticks)[0]


def predict_alight_times(elevator: Elevator, max_ticks: int = 100000) -> dict[int, int]:
    """Per-passenger predicted drop-off tick (relative). Used by the tests."""
    e = elevator.clone()
    out: dict[int, int] = {}
    remaining = len(e.onboard) + len(e.waiting)
    t = 0
    while remaining > 0 and t <= max_ticks:
        ev = e.step(t)
        if ev is not None:
            for pid in ev.alighted:
                out[pid] = t
            remaining -= len(ev.alighted)
        t += 1
    return out
