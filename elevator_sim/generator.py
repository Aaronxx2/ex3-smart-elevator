"""Time-based request generator driven by the simulation JSON.

Each traffic period is a Poisson process (exponential inter-arrival times) with
its own rate and its own traffic mix:
  up    : lobby -> random upper floor        (morning arrivals)
  down  : random upper floor -> lobby        (evening departures)
  inter : random floor -> other random floor (meetings, lunch...)
The same seed always produces the same list (reproducible experiments).
"""
from __future__ import annotations

import random

from .config import SimConfig
from .model import Request


def generate_requests(cfg: SimConfig, seed: int | None = None) -> list[Request]:
    rng = random.Random(cfg.traffic.seed if seed is None else seed)
    lobby = cfg.building.lobby_floor
    others = [f for f in range(cfg.building.floors) if f != lobby]
    raw: list[tuple[int, int, int]] = []
    for period in cfg.traffic.periods:
        if period.rate_per_minute <= 0:
            continue
        rate_per_s = period.rate_per_minute / 60.0
        up, down, _ = period.mix.normalized()
        t = float(period.start)
        while True:
            t += rng.expovariate(rate_per_s)
            if t >= period.end:
                break
            u = rng.random()
            if u < up:
                src, dst = lobby, rng.choice(others)
            elif u < up + down:
                src, dst = rng.choice(others), lobby
            else:
                src, dst = rng.sample(others, 2)
            raw.append((int(t), src, dst))
    raw.sort(key=lambda x: x[0])
    return [Request(i, t, s, d) for i, (t, s, d) in enumerate(raw)]
