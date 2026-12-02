"""Discrete-time building simulation (1 tick = 1 second).

Each tick ``t``:
  1. every request with ``time == t`` is allocated (online: the allocator only
     sees the present state, never the future requests) and given to its car;
  2. every car executes ``Elevator.step(t)``;
  3. a frame (positions, loads, doors, waiting people per floor) is recorded
     for the GUI.
The run ends when all requests have been delivered (or after max_drain_time).
"""
from __future__ import annotations

import math
import time as _time
from dataclasses import dataclass, field
from typing import Optional

from .allocators import Allocator
from .config import SimConfig
from .model import Building, Passenger, Request, StopEvent


@dataclass
class Frame:
    t: int
    positions: list[float]
    loads: list[int]
    doors: list[bool]
    waiting: list[int]          # people waiting per floor
    waiting_by_car: list[list[int]]  # [floor][car] people waiting for that car
    states: list[str]           # "doors" | "up" | "down" | "busy" | "idle"


@dataclass
class Metrics:
    allocator: str
    requests: int               # requests in the input list
    delivered: int              # wait/journey statistics are over these only
    undelivered: int            # > 0 only if max_drain_time cut the run short
    avg_wait: float
    avg_journey: float
    p95_journey: float
    max_journey: int
    total_journey: int          # the objective function
    total_stops: int
    floors_travelled: int
    end_time: int
    allocation_ms_avg: float
    allocator_stats: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class SimulationResult:
    passengers: list[Passenger]
    stops: list[StopEvent]
    frames: list[Frame] = field(default_factory=list)
    metrics: Optional[Metrics] = None


def _percentile(values: list[int], q: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    k = max(0, math.ceil(q * len(s)) - 1)
    return float(s[k])


class AllocationError(RuntimeError):
    """An allocator answered with a car that does not exist."""


class Simulator:
    def __init__(self, cfg: SimConfig, requests: list[Request], allocator: Allocator,
                 record_frames: bool = True):
        self.cfg = cfg
        self.building = Building.from_config(cfg)
        self.requests = sorted(requests, key=lambda r: (r.time, r.id))
        seen: set[int] = set()
        for r in self.requests:
            if r.time < 0:
                raise ValueError(f"invalid request {r}: time must be >= 0")
            if not self.building.is_valid_request(r):
                raise ValueError(f"invalid request {r}: floors must be distinct and inside the building")
            if r.id in seen:
                raise ValueError(f"duplicate request id {r.id}")
            seen.add(r.id)
        self.allocator = allocator
        self.record_frames = record_frames
        self.passengers: list[Passenger] = []
        self.stops: list[StopEvent] = []
        self.frames: list[Frame] = []
        self._alloc_seconds = 0.0

    def _frame(self, t: int) -> Frame:
        cars = self.building.elevators
        by_car = [[0] * len(cars) for _ in range(self.building.floors)]
        for k, e in enumerate(cars):
            for p in e.waiting:
                by_car[p.src][k] += 1
        return Frame(t, [e.position for e in cars], [e.load for e in cars],
                     [e.doors_open for e in cars], [sum(row) for row in by_car], by_car,
                     [e.status for e in cars])

    def run(self) -> SimulationResult:
        cars = self.building.elevators
        by_id = {e.id: e for e in cars}
        last_call = self.requests[-1].time if self.requests else 0
        horizon = last_call + self.cfg.simulation.max_drain_time
        i, t = 0, 0
        if self.record_frames:
            self.frames.append(self._frame(-1))
        while True:
            while i < len(self.requests) and self.requests[i].time <= t:
                r = self.requests[i]
                start = _time.perf_counter()
                decision = self.allocator.allocate(r, cars, t)
                self._alloc_seconds += _time.perf_counter() - start
                car = by_id.get(decision.elevator)
                if car is None:
                    raise AllocationError(f"allocator '{self.allocator.name}' chose car "
                                          f"{decision.elevator!r} for request {r.id}; "
                                          f"valid cars are {sorted(by_id)}")
                p = Passenger.from_request(r)
                car.assign(p)
                self.passengers.append(p)
                i += 1
            for e in cars:
                ev = e.step(t)
                if ev is not None:
                    self.stops.append(ev)
            if self.record_frames:
                self.frames.append(self._frame(t))
            t += 1
            if i >= len(self.requests) and not any(e.has_work for e in cars):
                break
            if t > horizon:
                break
        result = SimulationResult(self.passengers, self.stops, self.frames)
        result.metrics = self._metrics(t)
        return result

    def _metrics(self, end_time: int) -> Metrics:
        done = [p for p in self.passengers if p.alight_time is not None]
        journeys = [p.journey_time for p in done]
        waits = [p.wait_time for p in self.passengers if p.board_time is not None]
        n = len(self.passengers)
        return Metrics(
            allocator=self.allocator.name,
            requests=len(self.requests),
            delivered=len(done),
            undelivered=len(self.requests) - len(done),
            avg_wait=round(sum(waits) / len(waits), 2) if waits else 0.0,
            avg_journey=round(sum(journeys) / len(journeys), 2) if journeys else 0.0,
            p95_journey=_percentile(journeys, 0.95),
            max_journey=max(journeys) if journeys else 0,
            total_journey=sum(journeys),
            total_stops=len(self.stops),
            floors_travelled=sum(e.floors_travelled for e in self.building.elevators),
            end_time=end_time,
            allocation_ms_avg=round(1000 * self._alloc_seconds / n, 3) if n else 0.0,
            allocator_stats=self.allocator.stats(),
        )


def simulate(cfg: SimConfig, requests: list[Request], allocator: Allocator,
             record_frames: bool = True) -> SimulationResult:
    return Simulator(cfg, requests, allocator, record_frames).run()
