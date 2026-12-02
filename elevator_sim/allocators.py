"""Allocation strategies (Strategy pattern).

Every allocator answers one question, online, at the moment a call arrives:
"which car should serve request r given the current state of all cars?"
"""
from __future__ import annotations

import socket
import time as _time
from abc import ABC, abstractmethod
from dataclasses import dataclass

from .model import DOWN, IDLE, UP, Elevator, Passenger, Request
from .predictor import INFEASIBLE, predict
from . import protocol


@dataclass
class Decision:
    elevator: int
    cost: float


class Allocator(ABC):
    """Strategy interface.

    ``now`` is part of the interface for time-dependent strategies (e.g. peak
    detection or parking rules); the bundled strategies only use the car states.
    """
    name = "abstract"

    def __init__(self, floor_travel_time: int = 2, stop_time: int = 8, num_floors: int = 20,
                 max_ticks: int = 100000):
        self.floor_travel_time = floor_travel_time
        self.stop_time = stop_time
        self.num_floors = num_floors
        self.max_ticks = max_ticks

    @abstractmethod
    def allocate(self, request: Request, elevators: list[Elevator], now: int) -> Decision:
        ...

    def stats(self) -> dict:
        """Strategy-specific counters reported with the metrics."""
        return {}

    def close(self) -> None:
        """Release resources (sockets...)."""


class RoundRobinAllocator(Allocator):
    """Baseline: ignores the state completely."""
    name = "round_robin"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._next = 0

    def allocate(self, request, elevators, now):
        eid = elevators[self._next % len(elevators)].id
        self._next += 1
        return Decision(eid, 0)


class NearestCarAllocator(Allocator):
    """Baseline: textbook "nearest car" with a direction penalty, as used by
    conventional up/down-button controllers. Deliberately blind to load."""
    name = "nearest"

    # A car that moves away from the caller (or the wrong way) must first finish
    # its sweep; a full building height is a conservative estimate of that detour.
    WRONG_WAY_PENALTY_BUILDINGS = 2

    def cost(self, e: Elevator, r: Request) -> float:
        pos = e.position
        dist = abs(pos - r.src)
        if not e.has_work or e.dir == IDLE:
            return dist
        coming = (e.dir == UP and r.src >= pos) or (e.dir == DOWN and r.src <= pos)
        if coming and e.dir == r.direction:
            return dist
        return dist + self.WRONG_WAY_PENALTY_BUILDINGS * self.num_floors

    def allocate(self, request, elevators, now):
        best = min(elevators, key=lambda e: (self.cost(e, request), e.id))
        return Decision(best.id, self.cost(best, request))


class LoadAwareNearestCarAllocator(NearestCarAllocator):
    """Stronger baseline: nearest car, plus the stops its committed passengers
    will cause (each one ~ one stop of ``stop_time``), plus the wrong-way penalty
    when the car is already committed to its full capacity."""
    name = "nearest_load"

    def cost(self, e: Elevator, r: Request) -> float:
        committed = len(e.onboard) + len(e.waiting)
        stops_in_floors = committed * self.stop_time / self.floor_travel_time
        full = self.WRONG_WAY_PENALTY_BUILDINGS * self.num_floors if committed >= e.capacity else 0
        return super().cost(e, r) + stops_in_floors + full


class EtaInsertionAllocator(Allocator):
    """Our method: marginal-cost insertion using an exact forward simulation.

    cost(e) = [sum of predicted drop-off times of e's passengers WITH the new one]
            - [same sum WITHOUT it]
    = new passenger's own journey time + the delay it causes to everybody already
    assigned to e. Picking the minimum is a greedy step on the global objective
    (total journey time). Ties -> first car in the list.
    """
    name = "eta"

    def marginal_cost(self, e: Elevator, r: Request) -> int:
        base, _ = predict(e, None, self.max_ticks)
        with_new, _ = predict(e, Passenger.from_request(r), self.max_ticks)
        if base >= INFEASIBLE or with_new >= INFEASIBLE:
            return INFEASIBLE
        return with_new - base

    def cost(self, e: Elevator, r: Request) -> int:
        return self.marginal_cost(e, r)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.infeasible = 0   # decisions where no car could be predicted to empty in time

    def allocate(self, request, elevators, now):
        best_id, best_cost = -1, None
        for e in elevators:
            c = self.cost(e, request)
            if best_cost is None or c < best_cost:
                best_id, best_cost = e.id, c
        if best_cost is not None and best_cost >= INFEASIBLE:
            self.infeasible += 1
        return Decision(best_id, best_cost)

    def stats(self) -> dict:
        return {"infeasible_decisions": self.infeasible} if self.infeasible else {}


class EtaOwnJourneyAllocator(EtaInsertionAllocator):
    """Ablation of our method: same exact predictor, but the cost is only the new
    passenger's own predicted arrival (the delay caused to the others is ignored).
    Comparing it with ``eta`` measures what the marginal-cost term brings."""
    name = "eta_own"

    def cost(self, e: Elevator, r: Request) -> int:
        _, alight = predict(e, Passenger.from_request(r), self.max_ticks)
        return alight


class RemoteAllocator(Allocator):
    """Delegates the decision to the ESP32 (or its PC emulator) over TCP/WiFi.

    Robustness (made possible by the stateless protocol):
      * a failed exchange (timeout, reset, reboot of the board) closes the socket
        and is retried on a fresh connection up to ``retries`` times;
      * every reply is checked (request id, existing car), a bad one counts as a failure;
      * if the ESP stays unreachable, the call is decided locally by the same
        algorithm (``fallback=True``) and the link is retried after
        ``retry_interval_s`` seconds; with ``fallback=False`` the error is raised;
      * a snapshot the ESP would reject for its size (too many people in the
        building) is not sent: it is decided locally and counted as ``over_limit``.
    ``stats()`` reports round trips, reconnections, fallbacks and over_limit.
    """
    name = "remote"

    def __init__(self, host: str, port: int, timeout_s: float = 2.0, retries: int = 2,
                 retry_interval_s: float = 5.0, fallback: bool = True, **kwargs):
        super().__init__(**kwargs)
        self.host, self.port = host, port
        self.timeout_s = timeout_s
        self.retries = retries
        self.retry_interval_s = retry_interval_s
        self._local = EtaInsertionAllocator(**kwargs) if fallback else None
        self.sock: socket.socket | None = None
        self._buf = b""
        self._down_until = 0.0
        self.round_trips = 0
        self.reconnects = 0
        self.fallbacks = 0
        self.over_limit = 0
        self.last_error = ""

    # -------------------------------------------------------------- transport
    def _connect(self) -> None:
        self.sock = socket.create_connection((self.host, self.port), timeout=self.timeout_s)
        self.sock.settimeout(self.timeout_s)
        self._buf = b""

    def _drop(self) -> None:
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
        self.sock = None
        self._buf = b""

    def _readline(self) -> str:
        while b"\n" not in self._buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("ESP closed the connection")
            self._buf += chunk
        line, self._buf = self._buf.split(b"\n", 1)
        return line.decode("ascii", errors="replace").strip()

    def call(self, line: str) -> str:
        """One request/reply exchange, retried on a new connection if it fails."""
        last: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                if self.sock is None:
                    if attempt or self.round_trips:
                        self.reconnects += 1
                    self._connect()
                self.sock.sendall((line + "\n").encode("ascii"))
                reply = self._readline()
                self.round_trips += 1
                return reply
            except OSError as exc:      # includes timeouts, resets, refused connections
                last = exc
                self._drop()
        raise ConnectionError(f"ESP at {self.host}:{self.port} unreachable: {last}")

    def ping(self) -> str:
        return self.call("PING")

    # -------------------------------------------------------------- strategy
    def _remote_decision(self, request, elevators) -> Decision:
        msg = protocol.encode_alloc(request, elevators, self.floor_travel_time,
                                    self.stop_time, self.max_ticks)
        protocol.check_limits(elevators, msg)
        rid, eid, cost = protocol.decode_assign(self.call(msg))
        if rid != request.id:
            self._drop()   # stale reply: resynchronise on a fresh connection
            raise protocol.ProtocolError(f"reply for request {rid}, expected {request.id}")
        if eid not in {e.id for e in elevators}:
            raise protocol.ProtocolError(f"ESP chose car {eid}, which does not exist")
        return Decision(eid, cost)

    def allocate(self, request, elevators, now):
        if self._local is not None and _time.monotonic() < self._down_until:
            self.fallbacks += 1
            return self._local.allocate(request, elevators, now)
        try:
            return self._remote_decision(request, elevators)
        except protocol.SnapshotTooLarge as exc:
            if self._local is None:
                raise
            self.last_error = str(exc)
            self.over_limit += 1
            return self._local.allocate(request, elevators, now)
        except (ConnectionError, protocol.ProtocolError) as exc:
            if self._local is None:
                raise
            self.last_error = str(exc)
            if isinstance(exc, ConnectionError):
                self._down_until = _time.monotonic() + self.retry_interval_s
            self.fallbacks += 1
            return self._local.allocate(request, elevators, now)

    def stats(self) -> dict:
        return {"round_trips": self.round_trips, "reconnects": self.reconnects,
                "fallbacks": self.fallbacks, "over_limit": self.over_limit,
                "last_error": self.last_error}

    def close(self):
        self._drop()


LOCAL_ALLOCATORS = {
    RoundRobinAllocator.name: RoundRobinAllocator,
    NearestCarAllocator.name: NearestCarAllocator,
    LoadAwareNearestCarAllocator.name: LoadAwareNearestCarAllocator,
    EtaOwnJourneyAllocator.name: EtaOwnJourneyAllocator,
    EtaInsertionAllocator.name: EtaInsertionAllocator,
}
ALLOCATOR_NAMES = list(LOCAL_ALLOCATORS) + [RemoteAllocator.name]


def make_allocator(name: str, cfg) -> Allocator:
    common = dict(floor_travel_time=cfg.elevators.floor_travel_time,
                  stop_time=cfg.elevators.stop_time,
                  num_floors=cfg.building.floors,
                  max_ticks=cfg.simulation.max_prediction_ticks)
    if name == RemoteAllocator.name:
        esp = cfg.esp
        return RemoteAllocator(esp.host, esp.port, esp.timeout_s, esp.retries,
                               esp.retry_interval_s, esp.fallback, **common)
    if name not in LOCAL_ALLOCATORS:
        raise ValueError(f"unknown allocator '{name}' (choose from {ALLOCATOR_NAMES})")
    return LOCAL_ALLOCATORS[name](**common)
