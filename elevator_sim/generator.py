"""Time-based request generator (contract requests.csv).

Each traffic period of the run config is a Poisson process (exponential
inter-arrival times) with its own rate and mix:
  up    : lobby -> another floor       (morning arrivals)
  down  : another floor -> lobby       (evening departures)
  inter : floor -> another floor       (meetings, lunch...)
Only trips that at least one elevator serves are drawn (rule 6). Times are
rounded to 0.01 s; ids are R1, R2... in time order. The same seed always gives
the same list.
"""
from __future__ import annotations

import random

from .config import RunConfig
from .contract import Request, SimulationConfig

MAX_DRAWS = 1000


def generate_requests(cfg: SimulationConfig, run: RunConfig, seed: int | None = None) -> list[Request]:
    rng = random.Random(cfg.seed if seed is None else seed)
    b = cfg.building
    lobby = b.lobby
    others = [f for f in b.floors.floors if f != lobby]
    if not others:
        raise ValueError("the building needs at least two floors")

    def served(s, d):
        return any(e.serves(s, d) for e in b.elevators)

    raw = []
    for period in run.traffic.periods:
        if period.rate_per_minute <= 0:
            continue
        rate = period.rate_per_minute / 60.0
        up, down, _ = period.mix.normalized()
        t = period.start_s
        end = min(period.end_s, run.traffic.duration_s)
        while True:
            t += rng.expovariate(rate)
            if t >= end:
                break
            for _ in range(MAX_DRAWS):
                u = rng.random()
                if u < up:
                    src, dst = lobby, rng.choice(others)
                elif u < up + down:
                    src, dst = rng.choice(others), lobby
                else:
                    src, dst = rng.sample(others, 2) if len(others) > 1 else (lobby, others[0])
                if served(src, dst):
                    break
            else:
                raise ValueError("no elevator serves the generated trips; check the elevator floors")
            raw.append((round(t, 2), src, dst))
    raw.sort(key=lambda x: x[0])
    reqs = [Request(f"R{i + 1}", t, s, d) for i, (t, s, d) in enumerate(raw)]
    reqs.sort(key=lambda r: (r.time_s, r.request_id))      # contract order (ties by id)
    return reqs
