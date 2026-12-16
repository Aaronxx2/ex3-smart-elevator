"""One elevator car in continuous time: motion, doors, boarding, stop order.

The SAME class drives three things, so they can never disagree on the rules:
  * the simulator's real cars (random boarding times drawn from the seed);
  * the algorithm's internal model ("twin") of each car (mean boarding times);
  * the algorithm's predictions (a clone of a twin run forward to empty).
esp32/firmware/lib/allocator/car.cpp is a line-by-line C++ port: every
floating-point expression is written in the same order so that both give
bit-identical results (IEEE-754 doubles, no fused multiply-add).

Motion (contract, section 7): constant acceleration ``a`` up to ``vmax``,
cruise, then braking at ``a``. A car always stops at rest on a floor. While
moving it can take a new stop ahead of it if it can still brake in time
(distance >= v^2 / 2a); otherwise that stop waits for the next pass.

A stop: arrival -> doors open after door_open_s (this moment is the PICKUP /
DROPOFF time of the contract) -> riders get off -> the car decides the
direction it will leave in -> waiting riders of this floor going THAT way get
on in call order while there is room, each taking its boarding time -> doors
close in door_close_s -> next stop. Riders going the other way keep waiting
for the return pass. Riders who could not get on because the car was full are
rejected when the doors start to close; the simulator turns them into a new
request, as the contract says.

Stop order (directional collective control, SCAN): going in direction d, the
next stop is the nearest drop-off, or pick-up of a rider going d, ahead of the
car; if there is none, the farthest pick-up ahead (where the car turns round
for riders going the other way); if there is none, the same search in the
other direction. A car with no direction goes to the nearest stop (ties: the
upper one). A full car does not stop to pick up.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

from .contract import ElevatorSpec

INF = float("inf")
HORIZON_S = 1e6          # a plan (prediction, stop queue) that does not empty the car by then is cut

IDLE, MOVING, OPENING, OPEN, CLOSING = range(5)
PHASE_NAMES = ("idle", "moving", "opening", "open", "closing")


@dataclass(frozen=True)
class Rider:
    """A passenger as one car sees it (immutable: clones share riders)."""
    rid: str            # request id of the current call
    src: int
    dst: int
    bt: float           # time to get on (and the same to get off) this car, seconds
    t_call: float = 0.0  # time of the passenger's first call (metrics)
    origin: str = ""    # request id of the first call ("" = same as rid)


def rdir(r: Rider) -> int:
    """Direction of travel of a rider: +1 up, -1 down."""
    return 1 if r.dst > r.src else -1


def _nearer(best, s: int, f: int):
    """The stop nearer to floor f (ties: the upper one)."""
    if best is None or abs(s - f) < abs(best - f) or (abs(s - f) == abs(best - f) and s > best):
        return s
    return best


def profile(dist: float, v0: float, a: float, vmax: float):
    """Fastest way to cover ``dist`` floors and stop, starting at speed v0.

    Returns (peak speed, accelerating time, cruising time, braking time,
    distance covered while accelerating)."""
    vp = math.sqrt(a * dist + v0 * v0 / 2.0)
    if vp <= vmax:
        t1 = (vp - v0) / a
        if t1 < 0.0:
            t1 = 0.0
        t2 = 0.0
        t3 = vp / a
        d1 = (vp * vp - v0 * v0) / (2.0 * a)
    else:
        vp = vmax
        t1 = (vmax - v0) / a
        d1 = (vmax * vmax - v0 * v0) / (2.0 * a)
        d3 = vmax * vmax / (2.0 * a)
        t2 = (dist - d1 - d3) / vmax
        t3 = vmax / a
    return vp, t1, t2, t3, d1


def travel_time(dist: float, a: float, vmax: float) -> float:
    """Rest-to-rest time over ``dist`` floors."""
    _, t1, t2, t3, _ = profile(dist, 0.0, a, vmax)
    return t1 + t2 + t3


class Car:
    def __init__(self, spec: ElevatorSpec, capacity: int, keep_rejected: bool = False):
        self.spec = spec
        self.id = spec.id
        self.cap = capacity
        self.a = spec.acceleration_floors_per_s2
        self.vmax = spec.max_speed_floors_per_s
        self.keep_rejected = keep_rejected   # prediction mode: a rider who does not fit waits
        self.floor = spec.initial_floor      # at rest: current floor; moving: departure floor
        self.phase = IDLE
        self.dir = 0
        self.t_end = INF                     # end of the current phase
        self.now = 0.0                       # time the car has been advanced to
        self.onboard: list[Rider] = []
        self.waiting: list[Rider] = []       # assigned, not on board yet, in call order
        # motion segment
        self.m_t0 = 0.0
        self.m_x0 = 0.0
        self.m_v0 = 0.0
        self.m_target = self.floor
        self.m_vp = self.m_t1 = self.m_t2 = self.m_t3 = self.m_d1 = 0.0
        # statistics
        self.stops = 0
        self.distance = 0.0
        self.drop_sum = 0.0                  # sum of drop-off times (predictions)
        self.drops = 0
        self.watch = ""                      # rid whose drop-off time is recorded in watch_t
        self.watch_t = INF
        self.log: Optional[list] = None      # simulator: list of (event, rider, time, floor)

    # ------------------------------------------------------------- copies
    def clone(self, keep_rejected: bool = True) -> "Car":
        c = Car.__new__(Car)
        c.__dict__.update(self.__dict__)
        c.onboard = list(self.onboard)
        c.waiting = list(self.waiting)
        c.keep_rejected = keep_rejected
        c.log = None
        c.drop_sum = 0.0
        c.drops = 0
        c.watch = ""
        c.watch_t = INF
        return c

    # ------------------------------------------------------------- motion
    def _sv(self, t: float):
        """Distance covered since the segment started, and speed, at time t."""
        tau = t - self.m_t0
        a = self.a
        if tau <= self.m_t1:
            return self.m_v0 * tau + a * tau * tau / 2.0, self.m_v0 + a * tau
        tau = tau - self.m_t1
        if tau <= self.m_t2:
            return self.m_d1 + self.m_vp * tau, self.m_vp
        tau = tau - self.m_t2
        if tau > self.m_t3:
            tau = self.m_t3
        return self.m_d1 + self.m_vp * self.m_t2 + self.m_vp * tau - a * tau * tau / 2.0, self.m_vp - a * tau

    def position(self, t: float) -> float:
        if self.phase != MOVING:
            return float(self.floor)
        s, _ = self._sv(t)
        dist = abs(self.m_target - self.m_x0)
        if s > dist:
            s = dist
        return self.m_x0 + self.dir * s

    def _start_move(self, t: float, x0: float, v0: float, target: int) -> None:
        self.phase = MOVING
        self.dir = 1 if target > x0 else -1
        self.m_t0 = t
        self.m_x0 = x0
        self.m_v0 = v0
        self.m_target = target
        self.m_vp, self.m_t1, self.m_t2, self.m_t3, self.m_d1 = profile(abs(target - x0), v0, self.a, self.vmax)
        self.t_end = t + (self.m_t1 + self.m_t2 + self.m_t3)

    # -------------------------------------------------------------- stops
    def _next_stop(self, f: int, d: int):
        """Next floor to serve from rest on f, heading d (0 = no direction yet);
        f itself if the doors must open here; None if there is nothing to do."""
        room = len(self.onboard) < self.cap
        if d == 0:
            best = None
            for r in self.onboard:
                best = _nearer(best, r.dst, f)
            if room:
                for r in self.waiting:
                    best = _nearer(best, r.src, f)
            return best
        for e in (d, -d):
            best = None                       # drop-offs and same-way pick-ups ahead (f included)
            for r in self.onboard:
                if (r.dst - f) * e >= 0:
                    best = _nearer(best, r.dst, f)
            if room:
                for r in self.waiting:
                    if (r.src - f) * e >= 0 and rdir(r) == e:
                        best = _nearer(best, r.src, f)
            if best is not None:
                return best
            far = None                        # turn-around point: farthest pick-up ahead
            if room:
                for r in self.waiting:
                    if (r.src - f) * e > 0 and (far is None or abs(r.src - f) > abs(far - f)):
                        far = r.src
            if far is not None:
                return far
        return None

    def _depart_dir(self) -> int:
        """Doors open on self.floor, riders out: the direction the car will leave in."""
        f, d = self.floor, self.dir
        if d != 0:
            room = len(self.onboard) < self.cap
            for r in self.onboard:
                if (r.dst - f) * d > 0:
                    return d
            for r in self.waiting:
                if (r.src == f and rdir(r) == d) or (room and (r.src - f) * d > 0):
                    return d
        for r in self.waiting:
            if r.src == f:
                return rdir(r)               # first caller of this floor chooses
        return -d if (self.onboard or self.waiting) else 0

    def _plan(self, t: float) -> None:
        """Doors closed at rest on ``self.floor``: choose what to do next."""
        f = self.floor
        target = self._next_stop(f, self.dir)
        if target is None:
            self.phase, self.dir, self.t_end = IDLE, 0, INF
        elif target == f:
            self.phase = OPENING
            self.t_end = t + self.spec.door_open_s
        else:
            self._start_move(t, float(f), 0.0, target)

    def _event(self, kind: str, r: Rider, t: float) -> None:
        if self.log is not None:
            self.log.append((kind, r, t, self.floor))

    def fire(self) -> None:
        """End the current phase (at time self.t_end) and start the next one."""
        t = self.t_end
        self.now = t
        ph = self.phase
        if ph == MOVING:
            self.distance += abs(self.m_target - self.floor)
            self.floor = self.m_target
            self.phase = OPENING
            self.t_end = t + self.spec.door_open_s
        elif ph == OPENING:
            self.stops += 1
            busy = 0.0
            keep = []
            for r in self.onboard:
                if r.dst == self.floor:
                    busy += r.bt
                    self.drop_sum += t
                    self.drops += 1
                    if r.rid == self.watch:
                        self.watch_t = t
                    self._event("DROPOFF", r, t)
                else:
                    keep.append(r)
            self.onboard = keep
            self.dir = self._depart_dir()
            rest = []
            for r in self.waiting:
                if r.src == self.floor and rdir(r) == self.dir and len(self.onboard) < self.cap:
                    self.onboard.append(r)
                    busy += r.bt
                    self._event("PICKUP", r, t)
                else:
                    rest.append(r)
            self.waiting = rest
            self.phase = OPEN
            self.t_end = t + busy
        elif ph == OPEN:
            if not self.keep_rejected:
                rest = []
                for r in self.waiting:
                    if r.src == self.floor and rdir(r) == self.dir:
                        self._event("REJECT", r, t)
                    else:
                        rest.append(r)
                self.waiting = rest
            self.phase = CLOSING
            self.t_end = t + self.spec.door_close_s
        elif ph == CLOSING:
            self._plan(t)

    def advance(self, t: float) -> None:
        """Process every phase end up to and including time t."""
        while self.t_end <= t:
            self.fire()
        if t > self.now:
            self.now = t

    # ---------------------------------------------------------- assignment
    def assign(self, r: Rider, t: float) -> None:
        """Add a rider at time t (the car must have been advanced to t)."""
        self.now = t
        self.waiting.append(r)
        ph = self.phase
        if ph == IDLE:
            self._plan(t)
        elif ph == OPEN:
            if r.src == self.floor and len(self.onboard) < self.cap and (self.dir == 0 or rdir(r) == self.dir):
                self.waiting.pop()
                self.onboard.append(r)
                self.dir = rdir(r)
                self._event("PICKUP", r, t)
                self.t_end = self.t_end + r.bt
        elif ph == MOVING:
            if len(self.onboard) < self.cap and rdir(r) == self.dir:
                self._retarget(t, r.src)

    def _retarget(self, t: float, f: int) -> None:
        d = self.dir
        s, v = self._sv(t)
        x = self.m_x0 + d * s
        if (f - x) * d <= 0 or (self.m_target - f) * d <= 0:
            return                          # behind the car, or not before its target
        if abs(f - x) * 2.0 * self.a < v * v:
            return                          # too close to brake
        self._start_move(t, x, v, f)

    # ------------------------------------------------------------ reports
    def last_floor(self, t: float) -> int:
        """Current floor at rest; while moving, the last floor passed."""
        if self.phase != MOVING:
            return self.floor
        x = self.position(t)
        return math.floor(x + 1e-9) if self.dir > 0 else math.ceil(x - 1e-9)

    def queue(self) -> list[int]:
        """Planned stops in visiting order (the ElevatorState queue), first = next
        stop: the floors where the doors will open if no new rider comes, found
        by running a copy of the car (the order does not depend on timing)."""
        c = self.clone(keep_rejected=True)
        out = [c.floor] if c.phase == OPENING else []
        deadline = c.now + HORIZON_S
        while c.t_end < INF and c.t_end <= deadline:
            c.fire()
            if c.phase == OPENING and (not out or out[-1] != c.floor):
                out.append(c.floor)
        return out

    @property
    def has_work(self) -> bool:
        return self.phase != IDLE or bool(self.onboard) or bool(self.waiting)

    @property
    def status(self) -> str:
        if self.phase == MOVING:
            return "up" if self.dir > 0 else "down"
        return PHASE_NAMES[self.phase]

