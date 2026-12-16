"""Allocation algorithms behind the contract interface.

An algorithm only ever sees contract messages (contract/CONTRACT.md):
    configure(SimulationConfig)   once, before any request
    on_state(ElevatorState)       state report of one car
    on_request(Request) -> Response
It never reads the simulator's memory. So the Python algorithms, the ESP32 and
any classmate's algorithm are interchangeable, and ours can drive any
contract-compliant simulator.

Internal model ("twin"): the algorithm keeps one ``Car`` per elevator, fed with
its own decisions and run with MEAN boarding times. Every ElevatorState is
compared with the twin; if the reported stop queue differs (a stop already
served or not yet served, a rider who did not fit...), the twin is re-aligned
on the report (``resync``). This is the correction loop described in section 8
of the contract.
"""
from __future__ import annotations

import json
import math
import time as _time
from abc import ABC, abstractmethod
from typing import Optional

from . import protocol
from .car import CLOSING, HORIZON_S, INF, IDLE, MOVING, OPEN, OPENING, Car, Rider
from .contract import ContractError, ElevatorState, Request, Response, SimulationConfig
from .transport import SerialTransport, TcpTransport

INFEASIBLE = 1e18
PREDICT_HORIZON_S = HORIZON_S    # a prediction that does not empty the car by then is infeasible
DEFAULT_PASSENGER_WEIGHT_KG = 75.0   # the algorithm's own assumption (the contract has none)
PHANTOM = "~"                    # rider standing for a reported stop the algorithm cannot explain


class Algorithm(ABC):
    name = "abstract"

    @abstractmethod
    def configure(self, cfg: SimulationConfig) -> None: ...

    @abstractmethod
    def on_state(self, state: ElevatorState) -> None: ...

    @abstractmethod
    def on_request(self, request: Request) -> Response: ...

    def stats(self) -> dict:
        return {}

    def close(self) -> None:
        pass


# ----------------------------------------------------------------- twin base
class TwinAlgorithm(Algorithm):
    """Keeps the internal model; subclasses only choose among eligible cars."""

    def __init__(self, passenger_weight_kg: float = DEFAULT_PASSENGER_WEIGHT_KG):
        self.weight = passenger_weight_kg
        self.cfg: Optional[SimulationConfig] = None
        self.cars: list[Car] = []
        self.by_id: dict[str, Car] = {}
        self.resyncs = 0

    def configure(self, cfg: SimulationConfig) -> None:
        self.cfg = cfg
        self.cars = [Car(s, s.capacity(self.weight)) for s in cfg.building.elevators]
        self.by_id = {c.id: c for c in self.cars}
        self.height = cfg.building.floors.highest - cfg.building.floors.lowest

    def _car(self, eid: str) -> Car:
        car = self.by_id.get(eid)
        if car is None:
            raise ContractError(f"unknown elevator {eid!r}")
        return car

    def on_state(self, s: ElevatorState) -> None:
        car = self._car(s.elevator_id)
        car.advance(s.time_s)
        q = car.queue()
        if q == list(s.queue) and (s.queue or car.last_floor(s.time_s) == s.floor):
            return                                  # the twin agrees with the report
        resync(car, s)
        self.resyncs += 1

    def on_request(self, r: Request) -> Response:
        if self.cfg is None:
            raise ContractError("request received before the configuration")
        t = r.time_s
        for c in self.cars:
            c.advance(t)
        eligible = [c for c in self.cars if c.spec.serves(r.src, r.dst)]
        if not eligible:
            raise ContractError(f"request {r.request_id}: no elevator stops at both {r.src} and {r.dst}")
        car = self.choose(r, eligible)
        self.commit(r, car)
        return Response(r.request_id, car.id)

    def commit(self, r: Request, car: Car) -> None:
        """Record the decision in the twin."""
        t = max(r.time_s, car.now)
        car.advance(t)
        car.assign(Rider(r.request_id, r.src, r.dst, car.spec.boarding_time_s.mean, r.time_s), t)

    @abstractmethod
    def choose(self, r: Request, eligible: list[Car]) -> Car: ...

    def stats(self) -> dict:
        return {"resyncs": self.resyncs}


def resync(car: Car, s: ElevatorState) -> None:
    """Re-align a twin car on a report that disagrees with it.

    The report gives the floor and the ordered stop queue. Riders of the twin
    are kept if the queue still needs them: a waiting rider whose pick-up floor
    left the queue but whose destination is still in it is taken as on board;
    riders the queue no longer needs are dropped (delivered, or re-requested by
    the simulator). Stops that no known rider explains become anonymous
    "phantom" riders, so their delay still counts in the costs.

    Motion (the report has no speed): if the twin is moving towards the first
    stop of the queue, it keeps moving, from the reported floor and at its own
    speed (reduced if needed to stop at that floor); if its doors are working
    on the reported floor, they go on; otherwise the car is put at rest on the
    reported floor and plans its next move.
    """
    t = s.time_s
    qset = set(s.queue)
    onboard = [r for r in car.onboard if r.dst in qset]
    waiting = []
    for r in car.waiting:
        if r.src in qset:
            waiting.append(r)
        elif r.dst in qset:
            onboard.append(r)
    explained = {r.dst for r in onboard} | {r.src for r in waiting}
    for f in s.queue:
        if f not in explained:
            onboard.append(Rider(PHANTOM, f, f, car.spec.boarding_time_s.mean, t))
            explained.add(f)
    car.onboard = onboard
    car.waiting = waiting
    car.now = t
    q0 = s.queue[0] if s.queue else None
    if car.phase == MOVING and q0 is not None and (q0 - s.floor) * car.dir > 0:
        _, v = car._sv(t)
        x = float(s.floor)
        vb = math.sqrt(2.0 * car.a * abs(q0 - x))
        if v > vb:
            v = vb
        car.floor = s.floor
        car._start_move(t, x, v, q0)
        return
    if car.phase in (OPENING, OPEN, CLOSING) and car.floor == s.floor:
        return
    car.floor = s.floor
    if s.queue:
        car.dir = 1 if s.queue[0] > s.floor else (-1 if s.queue[0] < s.floor else 0)
    else:
        car.dir = 0
    car._plan(t)


def predict(car: Car, extra: Optional[Rider] = None):
    """Run a clone of the car until it is empty.

    Returns (sum of drop-off times of every rider, drop-off time of ``extra``).
    Riders who would not fit wait for the next visit (no re-request in a
    prediction)."""
    c = car.clone(keep_rejected=True)
    if extra is not None:
        c.watch = extra.rid
        c.assign(extra, c.now)
    deadline = c.now + PREDICT_HORIZON_S
    while c.t_end < INF:
        if c.t_end > deadline:
            return INFEASIBLE, INFEASIBLE
        c.fire()
    return c.drop_sum, c.watch_t


# ------------------------------------------------------------- algorithms
class RoundRobin(TwinAlgorithm):
    """Baseline: next eligible car in turn, state ignored."""
    name = "round_robin"

    def configure(self, cfg):
        super().configure(cfg)
        self._next = 0

    def choose(self, r, eligible):
        n = len(self.cars)
        for k in range(n):
            car = self.cars[(self._next + k) % n]
            if car in eligible:
                self._next = (self._next + k + 1) % n
                return car
        raise AssertionError("no eligible car")


class Nearest(TwinAlgorithm):
    """Baseline: textbook nearest car with a wrong-way penalty; blind to load."""
    name = "nearest"
    WRONG_WAY_PENALTY_BUILDINGS = 2

    def cost(self, c: Car, r: Request) -> float:
        pos = c.position(r.time_s)
        dist = abs(pos - r.src)
        if not c.has_work or c.phase == IDLE or c.dir == 0:
            return dist
        coming = (c.dir > 0 and r.src >= pos) or (c.dir < 0 and r.src <= pos)
        same = c.dir == (1 if r.dst > r.src else -1)
        if coming and same:
            return dist
        return dist + self.WRONG_WAY_PENALTY_BUILDINGS * self.height

    def choose(self, r, eligible):
        return min(eligible, key=lambda c: self.cost(c, r))   # min keeps the first on ties


class NearestLoad(Nearest):
    """Stronger baseline: nearest car + the stops its committed riders cause
    (converted to floors at full speed) + a penalty when it is fully booked."""
    name = "nearest_load"

    def cost(self, c, r):
        committed = len(c.onboard) + len(c.waiting)
        sp = c.spec
        stop_s = sp.door_open_s + sp.door_close_s + 2 * sp.boarding_time_s.mean
        full = self.WRONG_WAY_PENALTY_BUILDINGS * self.height if committed >= c.cap else 0
        return super().cost(c, r) + committed * stop_s * c.vmax + full


class EtaInsertion(TwinAlgorithm):
    """Our method: marginal cost by forward simulation of the twin.

    cost(car) = sum of predicted drop-off times WITH the new rider - WITHOUT it
              = the new rider's own trip + the delay it causes to every rider
                already given to that car.
    Request times are fixed, so this is exactly the increase of the total
    journey time (the contract's objective). Ties -> first car in the config.
    """
    name = "eta"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.infeasible = 0

    def cost(self, c: Car, r: Request) -> float:
        base, _ = predict(c)
        with_new, _ = predict(c, Rider(r.request_id, r.src, r.dst, c.spec.boarding_time_s.mean, r.time_s))
        if base >= INFEASIBLE or with_new >= INFEASIBLE:
            return INFEASIBLE
        return with_new - base

    def choose(self, r, eligible):
        best, best_cost = None, None
        for c in eligible:
            k = self.cost(c, r)
            if best_cost is None or k < best_cost:
                best, best_cost = c, k
        if best_cost >= INFEASIBLE:
            self.infeasible += 1
        return best

    def stats(self):
        d = super().stats()
        if self.infeasible:
            d["infeasible_decisions"] = self.infeasible
        return d


class EtaOwn(EtaInsertion):
    """Ablation: same predictor, but only the new rider's own arrival counts."""
    name = "eta_own"

    def cost(self, c, r):
        _, own = predict(c, Rider(r.request_id, r.src, r.dst, c.spec.boarding_time_s.mean, r.time_s))
        return own


class EtaOracle(EtaInsertion):
    """Reference for experiments only, NOT a contract algorithm: the same cost
    as ``eta``, computed on the simulator's real cars (exact positions, speeds,
    doors and the real boarding times of riders already assigned) instead of the
    twin. The gap between ``eta`` and this oracle is what the twin's
    approximation costs."""
    name = "eta_oracle"

    def bind_true_cars(self, cars: list[Car]) -> None:
        self.true_cars = {c.id: c for c in cars}

    def on_state(self, s):
        pass                                        # it sees the real cars

    def on_request(self, r):
        eligible = []
        for c in self.cars:
            if c.spec.serves(r.src, r.dst):
                twin = self.true_cars[c.id].clone(keep_rejected=False)   # never touch the real car
                twin.advance(r.time_s)
                eligible.append(twin)
        if not eligible:
            raise ContractError(f"request {r.request_id}: no elevator stops at both {r.src} and {r.dst}")
        return Response(r.request_id, self.choose(r, eligible).id)


# ----------------------------------------------------------------- remote
class RemoteAlgorithm(Algorithm):
    """The ESP32 (or its PC emulator) decides; this class is the PC side of the link.

    Messages are the contract's JSON objects, one per line. A local EtaInsertion
    "shadow" receives the same messages: it decides when the ESP cannot
    (unreachable, bad answer, message over the ESP limits) and it is told every
    ESP decision, so it stays in step. After a reconnection the configuration
    is sent again; the ESP keeps its state if it is the same configuration.
    """
    name = "remote"

    def __init__(self, host: str = "127.0.0.1", port: int = 5000, timeout_s: float = 2.0, retries: int = 2,
                 retry_interval_s: float = 5.0, fallback: bool = True, transport: str = "tcp",
                 serial_port: str = "", baudrate: int = 115200):
        self.retries = retries
        self.retry_interval_s = retry_interval_s
        self.fallback = fallback
        if transport == "serial":
            self.link = SerialTransport(serial_port, baudrate, timeout_s)
        elif transport == "tcp":
            self.link = TcpTransport(host, port, timeout_s)
        else:
            raise ValueError(f"unknown transport {transport!r}")
        self.shadow = EtaInsertion()
        self.cfg: Optional[SimulationConfig] = None
        self._config_line = ""
        self._configured = False        # config accepted on the current connection
        self._fresh = True              # next exchange starts a new run (RESET first)
        self._pending: list[str] = []   # state lines waiting for the next request
        self._down_until = 0.0
        self.round_trips = 0
        self.reconnects = 0
        self.fallbacks = 0
        self.over_limit = 0
        self.last_error = ""

    # ------------------------------------------------------------ link
    def _drop(self) -> None:
        self.link.close()
        self._configured = False

    def _exchange(self, lines: list[str]) -> list[str]:
        """Send lines (config first if needed) and read one reply per line."""
        last: Optional[Exception] = None
        for attempt in range(self.retries + 1):
            try:
                if not self.link.is_open:
                    if attempt or self.round_trips:
                        self.reconnects += 1
                    self.link.open()
                head = []
                if self._fresh:
                    head.append("RESET")            # new run: forget any earlier run's riders
                if not self._configured:
                    head.append(self._config_line)
                out = head + lines
                for line in out:
                    self.link.send(line)
                replies = [self.link.readline() for _ in out]
                if self._fresh:
                    if replies[0] != "OK":
                        raise protocol.ProtocolError(f"RESET refused: {replies[0]}")
                    self._fresh = False
                    replies = replies[1:]
                if not self._configured:
                    if replies[0] != "OK":
                        raise protocol.ProtocolError(f"configuration refused: {replies[0]}")
                    self._configured = True
                    replies = replies[1:]
                self.round_trips += 1
                return replies
            except OSError as exc:
                last = exc
                self._drop()
        raise ConnectionError(f"ESP at {self.link.describe()} unreachable: {last}")

    def ping(self) -> str:
        try:
            if not self.link.is_open:
                self.link.open()
            self.link.send("PING")
            return self.link.readline()
        finally:
            self._drop()

    # ------------------------------------------------------- algorithm
    def configure(self, cfg: SimulationConfig) -> None:
        self.cfg = cfg
        self.shadow.configure(cfg)
        self._config_line = cfg.to_json_line()
        self._configured = False
        # The ESP keeps its state when it gets the same configuration again: right
        # for a reconnection DURING a run, wrong for a new run of the same building
        # (it would start with the riders of the previous run). So a run starts
        # with RESET; reconnections afterwards only re-send the configuration.
        self._fresh = True
        if len(self._config_line) > protocol.MAX_LINE:
            raise protocol.ProtocolError("the configuration does not fit in one ESP message")

    def on_state(self, s: ElevatorState) -> None:
        self.shadow.on_state(s)
        self._pending.append(protocol.dumps(s.to_dict()))

    def on_request(self, r: Request) -> Response:
        states, self._pending = self._pending, []
        line = protocol.dumps(r.to_dict())
        riders = sum(len(c.onboard) + len(c.waiting) for c in self.shadow.cars)
        if riders + 1 > protocol.MAX_RIDERS or any(len(x) > protocol.MAX_LINE for x in states):
            self.over_limit += 1
            return self.shadow.on_request(r)
        if self.fallback and _time.monotonic() < self._down_until:
            self.fallbacks += 1
            return self.shadow.on_request(r)
        try:
            replies = self._exchange(states + [line])
            for rep in replies[:-1]:
                if rep != "OK":
                    raise protocol.ProtocolError(f"ESP refused a state report: {rep}")
            resp = protocol.decode_response(replies[-1])
            car = self.shadow.by_id.get(resp.elevator_id) if resp.request_id == r.request_id else None
            if car is None or not car.spec.serves(r.src, r.dst):
                raise protocol.ProtocolError(f"invalid answer {replies[-1]!r} to {r.request_id}")
        except (ConnectionError, protocol.ProtocolError) as exc:
            self._drop()
            self.last_error = str(exc)
            if not self.fallback:
                raise
            self.fallbacks += 1
            self._down_until = _time.monotonic() + self.retry_interval_s
            return self.shadow.on_request(r)
        for c in self.shadow.cars:
            c.advance(r.time_s)
        self.shadow.commit(r, car)
        return resp

    def stats(self) -> dict:
        return {"round_trips": self.round_trips, "reconnects": self.reconnects, "fallbacks": self.fallbacks,
                "over_limit": self.over_limit, "last_error": self.last_error}

    def close(self) -> None:
        self._drop()


LOCAL_ALGORITHMS = {cls.name: cls for cls in (RoundRobin, Nearest, NearestLoad, EtaOwn, EtaInsertion)}
ALGORITHM_NAMES = list(LOCAL_ALGORITHMS) + ["remote"]


def make_algorithm(name: str, run=None) -> Algorithm:
    if name in LOCAL_ALGORITHMS:
        return LOCAL_ALGORITHMS[name]()
    if name == "remote":
        esp = run.esp
        return RemoteAlgorithm(esp.host, esp.port, esp.timeout_s, esp.retries, esp.retry_interval_s,
                               esp.fallback, esp.transport, esp.serial_port, esp.baudrate)
    raise ValueError(f"unknown algorithm {name!r}; choose one of {ALGORITHM_NAMES}")
