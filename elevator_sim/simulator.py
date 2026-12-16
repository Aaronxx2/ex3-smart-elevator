"""Event-driven building simulation in continuous time (seconds, floats).

The simulator owns the real cars (``Car`` with random boarding times) and talks
to the algorithm only through contract messages:
    configure(SimulationConfig) once, then for every call:
    one ElevatorState per car (time = call time), then the Request -> Response.
The Response is checked (rule 8) before it is applied.

Event loop: the next event is either the end of a car phase (motion, doors,
boarding) or the next call; on a tie the car goes first. A rider who could not
get on a full car makes a new call when the doors close (contract, section 9),
with the id ``<first id>-r<n>``.

Random values: one standard normal draw per call of the input file, in file
order, from ``random.Random(seed)``. A rider's boarding time in car k is
``max(min_k, mean_k + std_k * z)``, so it does not depend on the algorithm and
every algorithm faces the same riders.
"""
from __future__ import annotations

import heapq
import math
import random
import time as _time
from dataclasses import dataclass, field
from typing import Optional

from .algorithms import Algorithm
from .car import INF, OPEN, Car, Rider
from .config import RunConfig
from .contract import ElevatorState, Request, SimulationConfig


class AllocationError(RuntimeError):
    """The algorithm broke the contract (unknown car, car not serving the floors...)."""


@dataclass
class Frame:
    t: float
    positions: list[float]
    loads: list[int]
    doors: list[bool]
    states: list[str]
    waiting: dict          # floor -> list of waiting riders' car indexes


@dataclass
class OutputRow:
    request_id: str
    time_s: float
    src: int
    dst: int
    elevator_id: str
    event: str             # ASSIGN | PICKUP | DROPOFF
    floor: int


@dataclass
class Trip:
    """One passenger, from the first call to the arrival (across re-requests)."""
    request_id: str
    t_call: float
    src: int
    dst: int
    elevator_id: str = ""
    t_pick: Optional[float] = None
    t_drop: Optional[float] = None
    calls: int = 0

    @property
    def wait(self) -> float:
        return self.t_pick - self.t_call

    @property
    def journey(self) -> float:
        return self.t_drop - self.t_call


@dataclass
class Metrics:
    algorithm: str
    requests: int
    delivered: int
    undelivered: int
    re_requests: int
    avg_wait: float
    avg_journey: float
    p95_journey: float
    max_journey: float
    total_journey: float       # the objective
    stops: int
    floors_travelled: float
    end_time: float
    decision_ms_avg: float
    algorithm_stats: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class SimulationResult:
    rows: list[OutputRow]
    trips: list[Trip]
    frames: list[Frame]
    metrics: Metrics
    floors: list[int]
    car_ids: list[str]


def percentile(values, q: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    return float(s[max(0, math.ceil(q * len(s)) - 1)])


class Simulator:
    def __init__(self, cfg: SimulationConfig, run: RunConfig, requests: list[Request],
                 algorithm: Algorithm, record_frames: bool = False):
        self.cfg = cfg
        self.run_cfg = run
        self.algorithm = algorithm
        self.record_frames = record_frames
        seen = set()
        for i, r in enumerate(requests):
            cfg.check_request(r)
            if r.request_id in seen:
                raise ValueError(f"duplicate request id {r.request_id}")
            seen.add(r.request_id)
            if i and (r.time_s, r.request_id) < (requests[i - 1].time_s, requests[i - 1].request_id):
                raise ValueError(f"requests must be sorted by time_s, then request_id "
                                 f"({requests[i - 1].request_id} comes before {r.request_id})")
        self.requests = requests
        self.ids = seen
        rng = random.Random(cfg.seed)
        self.z = {r.request_id: rng.gauss(0.0, 1.0) for r in requests}
        w = run.simulation.passenger_weight_kg
        self.cars = [Car(s, s.capacity(w)) for s in cfg.building.elevators]
        self.log: list = []
        for c in self.cars:
            c.log = self.log
        self.by_id = {c.id: c for c in self.cars}
        self.floors = list(cfg.building.floors.floors)
        self.rows: list[OutputRow] = []
        self.trips: dict[str, Trip] = {}
        self.frames: list[Frame] = []
        self.re_requests = 0
        self._decision_s = 0.0
        self._decisions = 0

    # ------------------------------------------------------------ helpers
    def _state(self, c: Car, t: float) -> ElevatorState:
        return ElevatorState(c.id, t, c.last_floor(t), tuple(c.queue()), len(c.onboard),
                             len(c.onboard) * self.run_cfg.simulation.passenger_weight_kg)

    def _frame(self, t: float) -> Frame:
        waiting: dict = {}
        for k, c in enumerate(self.cars):
            for r in c.waiting:
                waiting.setdefault(r.src, []).append(k)
        return Frame(t, [c.position(t) for c in self.cars], [len(c.onboard) for c in self.cars],
                     [c.phase == OPEN for c in self.cars], [c.status for c in self.cars], waiting)

    def _drain_log(self) -> list:
        out = []
        for kind, r, t, floor in self.log:
            trip = self.trips[r.origin or r.rid]
            if kind == "PICKUP":
                trip.t_pick = t
            elif kind == "DROPOFF":
                trip.t_drop = t
            if kind == "REJECT":
                out.append((t, r))
            else:
                self.rows.append(OutputRow(r.rid, t, r.src, r.dst, trip.elevator_id, kind, floor))
        self.log.clear()
        return out

    def _new_id(self, origin: str) -> str:
        n = 2
        while f"{origin}-r{n}" in self.ids:
            n += 1
        rid = f"{origin}-r{n}"
        self.ids.add(rid)
        return rid

    # ---------------------------------------------------------------- run
    def run(self) -> SimulationResult:
        self.algorithm.configure(self.cfg)
        if hasattr(self.algorithm, "bind_true_cars"):      # experiments only (eta_oracle)
            self.algorithm.bind_true_cars(self.cars)
        calls: list = []            # heap of (time, seq, Request, origin)
        seq = 0
        for r in self.requests:
            heapq.heappush(calls, (r.time_s, seq, r, r.request_id))
            seq += 1
            self.trips[r.request_id] = Trip(r.request_id, r.time_s, r.src, r.dst)
        last_call = self.requests[-1].time_s if self.requests else 0.0
        horizon = last_call + self.run_cfg.simulation.max_drain_s
        dt = self.run_cfg.simulation.frame_interval_s
        frame_k = 0
        end = 0.0
        while True:
            car = min(self.cars, key=lambda c: c.t_end)       # first car on ties
            t_call = calls[0][0] if calls else INF
            t_next = min(car.t_end, t_call)
            if t_next == INF or t_next > horizon:
                break
            if self.record_frames:
                while frame_k * dt < t_next:
                    self.frames.append(self._frame(frame_k * dt))
                    frame_k += 1
            end = t_next
            if car.t_end <= t_call:
                car.fire()
                for t, r in self._drain_log():
                    origin = r.origin or r.rid
                    rid = self._new_id(origin)
                    self.re_requests += 1
                    heapq.heappush(calls, (t, seq, Request(rid, t, r.src, r.dst), origin))
                    seq += 1
                continue
            _, _, req, origin = heapq.heappop(calls)
            self._allocate(req, origin)
        if self.record_frames:
            self.frames.append(self._frame(end))
        return SimulationResult(self.rows, list(self.trips.values()), self.frames, self._metrics(end),
                                self.floors, [c.id for c in self.cars])

    def _allocate(self, req: Request, origin: str) -> None:
        t = req.time_s
        start = _time.perf_counter()
        for c in self.cars:
            self.algorithm.on_state(self._state(c, t))
        resp = self.algorithm.on_request(req)
        self._decision_s += _time.perf_counter() - start
        self._decisions += 1
        try:
            spec = self.cfg.check_response(req, resp)
        except ValueError as exc:
            raise AllocationError(f"algorithm '{self.algorithm.name}': {exc}") from None
        car = self.by_id[spec.id]
        trip = self.trips[origin]
        trip.elevator_id = car.id
        trip.calls += 1
        self.rows.append(OutputRow(req.request_id, t, req.src, req.dst, car.id, "ASSIGN", req.src))
        bt = spec.boarding_time_s.sample(self.z[origin])
        car.assign(Rider(req.request_id, req.src, req.dst, bt, trip.t_call, origin), t)
        self._drain_log()

    def _metrics(self, end: float) -> Metrics:
        done = [p for p in self.trips.values() if p.t_drop is not None]
        journeys = [p.journey for p in done]
        waits = [p.wait for p in self.trips.values() if p.t_pick is not None]
        return Metrics(
            algorithm=self.algorithm.name,
            requests=len(self.requests),
            delivered=len(done),
            undelivered=len(self.requests) - len(done),
            re_requests=self.re_requests,
            avg_wait=round(sum(waits) / len(waits), 2) if waits else 0.0,
            avg_journey=round(sum(journeys) / len(journeys), 2) if journeys else 0.0,
            p95_journey=round(percentile(journeys, 0.95), 2),
            max_journey=round(max(journeys), 2) if journeys else 0.0,
            total_journey=round(sum(journeys), 2),
            stops=sum(c.stops for c in self.cars),
            floors_travelled=round(sum(c.distance for c in self.cars), 2),
            end_time=round(end, 2),
            decision_ms_avg=round(1000 * self._decision_s / self._decisions, 3) if self._decisions else 0.0,
            algorithm_stats=self.algorithm.stats(),
        )


def simulate(cfg: SimulationConfig, run: RunConfig, requests: list[Request], algorithm: Algorithm,
             record_frames: bool = False) -> SimulationResult:
    return Simulator(cfg, run, requests, algorithm, record_frames).run()
