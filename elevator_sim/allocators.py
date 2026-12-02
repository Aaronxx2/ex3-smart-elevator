"""Allocation strategies (Strategy pattern).

Every allocator answers one question, online, at the moment a call arrives:
"which car should serve request r given the current state of all cars?"
"""
from __future__ import annotations

import socket
from abc import ABC, abstractmethod
from dataclasses import dataclass

from .model import DOWN, IDLE, UP, Elevator, Passenger, Request
from .predictor import INFEASIBLE, predict_alight_sum
from . import protocol


@dataclass
class Decision:
    elevator: int
    cost: float


class Allocator(ABC):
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

    def close(self) -> None:
        """Release resources (sockets...)."""


class RoundRobinAllocator(Allocator):
    """Baseline 1: ignores the state completely."""
    name = "round_robin"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._next = 0

    def allocate(self, request, elevators, now):
        eid = elevators[self._next % len(elevators)].id
        self._next += 1
        return Decision(eid, 0)


class NearestCarAllocator(Allocator):
    """Baseline 2: classic "nearest car" with a direction penalty (what most
    conventional up/down-button controllers do)."""
    name = "nearest"

    def cost(self, e: Elevator, r: Request) -> float:
        pos = e.position
        dist = abs(pos - r.src)
        if not e.has_work or e.dir == IDLE:
            return dist
        coming = (e.dir == UP and r.src >= pos) or (e.dir == DOWN and r.src <= pos)
        if coming and e.dir == r.direction:
            return dist
        return dist + 2 * self.num_floors   # must first finish its current sweep

    def allocate(self, request, elevators, now):
        best = min(elevators, key=lambda e: (self.cost(e, request), e.id))
        return Decision(best.id, self.cost(best, request))


class EtaInsertionAllocator(Allocator):
    """Our method: marginal-cost insertion using an exact forward simulation.

    cost(e) = [sum of predicted drop-off times of e's passengers WITH the new one]
            - [same sum WITHOUT it]
    = new passenger's own journey time + the delay it causes to everybody already
    assigned to e. Picking the minimum is a greedy step on the global objective
    (total journey time). Ties -> smallest elevator id.
    """
    name = "eta"

    def marginal_cost(self, e: Elevator, r: Request) -> int:
        base = predict_alight_sum(e, None, self.max_ticks)
        with_new = predict_alight_sum(e, Passenger.from_request(r), self.max_ticks)
        if base >= INFEASIBLE or with_new >= INFEASIBLE:
            return INFEASIBLE
        return with_new - base

    def allocate(self, request, elevators, now):
        best_id, best_cost = -1, None
        for e in elevators:
            c = self.marginal_cost(e, request)
            if best_cost is None or c < best_cost:
                best_id, best_cost = e.id, c
        return Decision(best_id, best_cost)


class RemoteAllocator(Allocator):
    """Delegates the decision to the ESP32 (or its PC emulator) over TCP/WiFi."""
    name = "remote"

    def __init__(self, host: str, port: int, timeout_s: float = 2.0, **kwargs):
        super().__init__(**kwargs)
        self.host, self.port = host, port
        self.sock = socket.create_connection((host, port), timeout=timeout_s)
        self.sock.settimeout(timeout_s)
        self._buf = b""
        self.round_trips = 0

    def _readline(self) -> str:
        while b"\n" not in self._buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("ESP closed the connection")
            self._buf += chunk
        line, self._buf = self._buf.split(b"\n", 1)
        return line.decode("ascii").strip()

    def call(self, line: str) -> str:
        self.sock.sendall((line + "\n").encode("ascii"))
        self.round_trips += 1
        return self._readline()

    def ping(self) -> str:
        return self.call("PING")

    def allocate(self, request, elevators, now):
        msg = protocol.encode_alloc(request, elevators, self.floor_travel_time,
                                    self.stop_time, self.max_ticks)
        reply = self.call(msg)
        rid, eid, cost = protocol.decode_assign(reply)
        if rid != request.id:
            raise protocol.ProtocolError(f"reply for request {rid}, expected {request.id}")
        return Decision(eid, cost)

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


LOCAL_ALLOCATORS = {
    RoundRobinAllocator.name: RoundRobinAllocator,
    NearestCarAllocator.name: NearestCarAllocator,
    EtaInsertionAllocator.name: EtaInsertionAllocator,
}


def make_allocator(name: str, cfg) -> Allocator:
    common = dict(floor_travel_time=cfg.elevators.floor_travel_time,
                  stop_time=cfg.elevators.stop_time,
                  num_floors=cfg.building.floors,
                  max_ticks=cfg.simulation.max_prediction_ticks)
    if name == RemoteAllocator.name:
        return RemoteAllocator(cfg.esp.host, cfg.esp.port, cfg.esp.timeout_s, **common)
    if name not in LOCAL_ALLOCATORS:
        raise ValueError(f"unknown allocator '{name}' (choose from {sorted(LOCAL_ALLOCATORS) + ['remote']})")
    return LOCAL_ALLOCATORS[name](**common)
