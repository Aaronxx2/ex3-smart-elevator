"""Core domain model: requests/passengers, stop events and the elevator car.

Time is discrete (1 tick = 1 second). The elevator behaviour defined in
``Elevator.step`` is the single source of truth: the simulator, the ETA
predictor and the C++ allocator (ESP32 firmware) all follow exactly these rules.

Rules of one tick (``step``):
  1. Doors open           -> count down ``door_left`` and do nothing else.
  2. Moving between floors -> count down ``moving_left``; when it reaches 0 the
     car arrives at the next floor. If someone must get in/out there it stops
     (exchange + doors open for ``stop_time`` ticks), otherwise it picks the next
     direction and keeps moving without losing a tick.
  3. At rest on a floor    -> stop if needed, otherwise pick a direction and
     start moving (the departure costs this tick: models acceleration).

Direction choice (``choose_direction``) is the classic collective/SCAN rule:
keep going while there are targets ahead, otherwise reverse; from rest go to the
nearest target (ties -> up).
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Optional

UP, IDLE, DOWN = 1, 0, -1


@dataclass(frozen=True)
class Request:
    """A destination-dispatch call: at ``time`` someone at ``src`` asks for ``dst``."""
    id: int
    time: int
    src: int
    dst: int

    @property
    def direction(self) -> int:
        if self.dst == self.src:
            return IDLE
        return UP if self.dst > self.src else DOWN


@dataclass
class Passenger:
    """A request once it has been allocated to an elevator (tracks its lifecycle)."""
    id: int
    time: int
    src: int
    dst: int
    elevator: int = -1
    board_time: Optional[int] = None
    alight_time: Optional[int] = None

    @staticmethod
    def from_request(r: Request) -> "Passenger":
        return Passenger(r.id, r.time, r.src, r.dst)

    @property
    def wait_time(self) -> Optional[int]:
        return None if self.board_time is None else self.board_time - self.time

    @property
    def journey_time(self) -> Optional[int]:
        """The objective of the assignment: call -> arrival at destination."""
        return None if self.alight_time is None else self.alight_time - self.time


@dataclass
class StopEvent:
    time: int
    elevator: int
    floor: int
    boarded: list[int] = field(default_factory=list)
    alighted: list[int] = field(default_factory=list)


class Elevator:
    def __init__(self, eid: int, floor: int, capacity: int,
                 floor_travel_time: int, stop_time: int):
        self.id = eid
        self.floor = floor
        self.dir = IDLE
        self.moving_left = 0          # ticks until the next floor is reached (0 = standing at `floor`)
        self.door_left = 0            # ticks until the doors are closed again (0 = closed)
        self.capacity = capacity
        self.floor_travel_time = floor_travel_time
        self.stop_time = stop_time
        self.onboard: list[Passenger] = []
        self.waiting: list[Passenger] = []   # allocated, not yet picked up; FIFO = allocation order
        self.floors_travelled = 0
        self.stops = 0

    # ----------------------------------------------------------------- queries
    @property
    def load(self) -> int:
        return len(self.onboard)

    @property
    def doors_open(self) -> bool:
        return self.door_left > 0

    @property
    def has_work(self) -> bool:
        return bool(self.onboard or self.waiting)

    @property
    def position(self) -> float:
        """Continuous position (floors), used by the GUI and the nearest-car heuristic."""
        if self.moving_left > 0:
            done = self.floor_travel_time - self.moving_left
            return self.floor + self.dir * done / self.floor_travel_time
        return float(self.floor)

    @property
    def status(self) -> str:
        if self.door_left > 0:
            return "doors"
        if self.moving_left > 0:
            return "up" if self.dir == UP else "down"
        return "busy" if self.has_work else "idle"

    def targets(self) -> list[int]:
        return [p.dst for p in self.onboard] + [p.src for p in self.waiting]

    # ----------------------------------------------------------------- commands
    def assign(self, p: Passenger) -> None:
        """Queue an allocated passenger. Boarding at a floor is FIFO in allocation
        order (= call order), which is also the order sent to the ESP32."""
        p.elevator = self.id
        self.waiting.append(p)

    def clone(self) -> "Elevator":
        """Deep-enough copy for what-if predictions (passengers are copied too)."""
        e = copy.copy(self)
        e.onboard = [copy.copy(p) for p in self.onboard]
        e.waiting = [copy.copy(p) for p in self.waiting]
        return e

    # ------------------------------------------------------------------ physics
    def needs_stop(self) -> bool:
        if any(p.dst == self.floor for p in self.onboard):
            return True
        return len(self.onboard) < self.capacity and any(p.src == self.floor for p in self.waiting)

    def choose_direction(self) -> int:
        targets = [f for f in self.targets() if f != self.floor]
        above = any(f > self.floor for f in targets)
        below = any(f < self.floor for f in targets)
        if self.dir == UP and above:
            return UP
        if self.dir == DOWN and below:
            return DOWN
        if not above and not below:
            return IDLE
        if above and not below:
            return UP
        if below and not above:
            return DOWN
        nearest_up = min(f for f in targets if f > self.floor) - self.floor
        nearest_down = self.floor - max(f for f in targets if f < self.floor)
        return UP if nearest_up <= nearest_down else DOWN

    def _exchange(self, t: int) -> StopEvent:
        ev = StopEvent(t, self.id, self.floor)
        staying = []
        for p in self.onboard:
            if p.dst == self.floor:
                p.alight_time = t
                ev.alighted.append(p.id)
            else:
                staying.append(p)
        self.onboard = staying
        still_waiting = []
        for p in self.waiting:
            if p.src == self.floor and len(self.onboard) < self.capacity:
                p.board_time = t
                self.onboard.append(p)
                ev.boarded.append(p.id)
            else:
                still_waiting.append(p)
        self.waiting = still_waiting
        self.door_left = self.stop_time
        self.stops += 1
        return ev

    def _depart(self) -> None:
        self.dir = self.choose_direction()
        if self.dir != IDLE:
            self.moving_left = self.floor_travel_time

    def step(self, t: int) -> Optional[StopEvent]:
        """Advance one tick (labelled ``t``). Returns a StopEvent when the car stops."""
        if self.door_left > 0:
            self.door_left -= 1
            return None
        if self.moving_left > 0:
            self.moving_left -= 1
            if self.moving_left > 0:
                return None
            self.floor += self.dir
            self.floors_travelled += 1
            if self.needs_stop():
                return self._exchange(t)
            self._depart()
            return None
        if self.needs_stop():
            return self._exchange(t)
        self._depart()
        return None


@dataclass
class Building:
    floors: int
    lobby_floor: int
    elevators: list[Elevator]

    @staticmethod
    def from_config(cfg) -> "Building":
        e = cfg.elevators
        cars = [Elevator(i, e.initial_floors[i], e.capacity, e.floor_travel_time, e.stop_time)
                for i in range(e.count)]
        return Building(cfg.building.floors, cfg.building.lobby_floor, cars)

    def is_valid_request(self, r: Request) -> bool:
        return 0 <= r.src < self.floors and 0 <= r.dst < self.floors and r.src != r.dst
