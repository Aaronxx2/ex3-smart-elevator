"""The car model: motion profile, stop timeline, capacity, stop order."""
import math

import pytest

from elevator_sim.car import CLOSING, IDLE, MOVING, OPEN, OPENING, Car, Rider, profile, travel_time
from tests.conftest import elevator, make_cfg


def car(**kw) -> Car:
    spec = make_cfg([elevator("A", **kw)]).building.elevators[0]
    c = Car(spec, spec.max_persons)
    c.log = []
    return c


def run_until_idle(c: Car, limit=10_000):
    for _ in range(limit):
        if c.t_end == math.inf:
            return
        c.fire()
    raise AssertionError("car never became idle")


# ------------------------------------------------------------- motion
def test_short_trip_never_reaches_full_speed():
    # a = 0.5, vmax = 1: full speed needs vmax^2/a = 2 floors
    assert travel_time(1, 0.5, 1.0) == pytest.approx(2 * math.sqrt(1 / 0.5))


def test_long_trip_is_trapezoidal():
    assert travel_time(10, 0.5, 1.0) == pytest.approx(10 / 1.0 + 1.0 / 0.5)


def test_profile_from_moving_start():
    vp, t1, t2, t3, d1 = profile(5.0, 1.0, 0.5, 1.0)     # already at full speed
    assert t1 == 0 and vp == 1.0 and t3 == pytest.approx(2.0)
    assert t2 == pytest.approx((5 - 1) / 1.0)            # braking takes 1 floor


def test_position_is_continuous_and_reaches_target():
    c = car()
    c.assign(Rider("r", 0, 7, 1.0), 0.0)
    while c.phase != MOVING:
        c.fire()
    t0, t1 = c.m_t0, c.t_end
    xs = [c.position(t0 + (t1 - t0) * k / 200) for k in range(201)]
    assert all(b >= a - 1e-12 for a, b in zip(xs, xs[1:]))
    assert xs[0] == 0 and xs[-1] == pytest.approx(7)


# ----------------------------------------------------------- timeline
def test_single_trip_timeline():
    c = car()                       # doors 2 s / 2 s, boarding 1 s
    r = Rider("r", 0, 5, 1.0)
    c.assign(r, 10.0)
    run_until_idle(c)
    events = [(k, t, f) for k, _, t, f in c.log]
    pick_t = 10.0 + 2.0                              # doors open on the floor where the car waits
    depart = pick_t + 1.0 + 2.0                      # boarding + door closing
    drop_t = depart + travel_time(5, 0.5, 1.0) + 2.0
    assert events == [("PICKUP", pick_t, 0), ("DROPOFF", pytest.approx(drop_t), 5)]
    assert c.phase == IDLE and c.floor == 5 and c.stops == 2 and c.distance == 5


def test_rider_joins_while_doors_are_open():
    c = car()
    c.assign(Rider("a", 0, 5, 1.0), 0.0)
    c.fire()                                         # doors open at t=2, boarding until t=3
    assert c.phase == OPEN and c.t_end == 3.0
    c.assign(Rider("b", 0, 6, 1.5), 2.5)
    assert c.t_end == 4.5                            # boarding time added to the dwell
    assert [k for k, *_ in c.log] == ["PICKUP", "PICKUP"]


def test_car_takes_a_stop_ahead_only_if_it_can_brake():
    c = car()
    c.assign(Rider("a", 0, 9, 1.0), 0.0)
    while c.phase != MOVING:
        c.fire()
    start = c.m_t0
    c.assign(Rider("b", 6, 8, 1.0), start + 2.0)     # far ahead: retarget
    assert c.m_target == 6
    c2 = car()
    c2.assign(Rider("a", 0, 9, 1.0), 0.0)
    while c2.phase != MOVING:
        c2.fire()
    t = c2.m_t0 + 8.3                                # cruising at 1 floor/s, at floor 7.3
    x = c2.position(t)
    nxt = math.floor(x) + 1                          # 0.7 floor ahead, braking needs v^2/2a = 1
    c2.assign(Rider("b", nxt, 9, 1.0), t)
    assert c2.m_target == 9


def test_full_car_rejects_and_prediction_mode_waits():
    c = car(max_persons=1)
    c.assign(Rider("a", 0, 5, 1.0), 0.0)
    c.assign(Rider("b", 0, 6, 1.0), 0.0)
    p = c.clone(keep_rejected=True)
    run_until_idle(c)
    assert ("REJECT", "b") in [(k, r.rid) for k, r, *_ in c.log]
    p.log = []
    run_until_idle(p)
    assert [(k, r.rid) for k, r, *_ in p.log if k == "DROPOFF"] == [("DROPOFF", "a"), ("DROPOFF", "b")]


def test_full_car_does_not_stop_for_pickups():
    c = car(max_persons=1)
    c.assign(Rider("a", 0, 9, 1.0), 0.0)
    while c.phase != MOVING:
        c.fire()
    c.assign(Rider("b", 5, 8, 1.0), c.m_t0 + 0.5)
    assert c.m_target == 9


def test_idle_car_reopens_for_a_call_on_its_floor():
    c = car()
    c.assign(Rider("a", 0, 3, 1.0), 0.0)
    run_until_idle(c)
    c.log.clear()
    c.assign(Rider("b", 3, 0, 1.0), 100.0)
    assert c.phase == OPENING and c.t_end == 102.0


# ---------------------------------------------------------- stop order
def events(c):
    return [(k, r.rid, f) for k, r, _, f in c.log if k in ("PICKUP", "DROPOFF")]


def test_car_going_up_does_not_take_a_rider_going_down():
    c = car()
    c.assign(Rider("a", 0, 9, 1.0), 0.0)
    while c.phase != MOVING:
        c.fire()
    c.assign(Rider("b", 5, 2, 1.0), c.m_t0 + 0.5)
    assert c.m_target == 9                              # passes floor 5 without stopping
    assert c.queue() == [9, 5, 2]
    run_until_idle(c)
    assert events(c) == [("PICKUP", "a", 0), ("DROPOFF", "a", 9), ("PICKUP", "b", 5), ("DROPOFF", "b", 2)]


def test_riders_of_one_floor_going_opposite_ways_board_on_separate_passes():
    c = car(initial_floor=4)
    c.assign(Rider("up", 4, 8, 1.0), 0.0)
    c.assign(Rider("down", 4, 1, 1.0), 0.0)
    run_until_idle(c)
    assert events(c) == [("PICKUP", "up", 4), ("DROPOFF", "up", 8), ("PICKUP", "down", 4), ("DROPOFF", "down", 1)]


def test_car_turns_round_at_the_farthest_call_going_the_other_way():
    c = car()
    c.assign(Rider("a", 0, 3, 1.0), 0.0)
    c.assign(Rider("c", 7, 5, 1.0), 0.0)
    c.assign(Rider("d", 6, 2, 1.0), 0.0)
    run_until_idle(c)
    assert [f for k, _, f in events(c)] == [0, 3, 7, 6, 5, 2]


def test_full_car_rejects_only_riders_going_its_way():
    c = car(max_persons=1, initial_floor=3)
    c.assign(Rider("a", 3, 5, 1.0), 0.0)
    c.assign(Rider("b", 3, 6, 1.0), 0.0)               # same way, no room -> new call
    c.assign(Rider("x", 3, 1, 1.0), 0.0)               # other way -> waits for the return pass
    run_until_idle(c)
    assert ("REJECT", "b") in [(k, r.rid) for k, r, *_ in c.log]
    assert ("REJECT", "x") not in [(k, r.rid) for k, r, *_ in c.log]
    assert ("PICKUP", "x", 3) in events(c)


def test_queue_is_the_order_in_which_the_doors_will_open():
    import random
    rng = random.Random(3)
    for trial in range(40):
        c = car(initial_floor=rng.randint(0, 9), max_persons=20, max_weight_kg=2000)
        for i in range(rng.randint(1, 8)):
            src, dst = rng.sample(range(0, 10), 2)
            c.assign(Rider(f"r{i}", src, dst, 1.0), c.now)
            for _ in range(rng.randint(0, 6)):
                if c.t_end < math.inf:
                    c.fire()
        q = c.queue()
        opened = [c.floor] if c.phase == OPENING else []
        while c.t_end < math.inf:
            c.fire()
            if c.phase == OPENING and (not opened or opened[-1] != c.floor):
                opened.append(c.floor)
        assert q == opened, trial


def test_queue_reports_target_first_and_keeps_direction():
    c = car()
    c.assign(Rider("a", 0, 9, 1.0), 0.0)
    c.assign(Rider("b", 0, 3, 1.0), 0.0)
    while c.phase != MOVING:
        c.fire()
    assert c.queue() == [3, 9]
    assert c.last_floor(c.m_t0 + 0.1) == 0


def test_car_keeps_its_direction_before_turning_back():
    c = car()
    c.assign(Rider("a", 0, 6, 1.0), 0.0)
    while not (c.phase == OPEN and c.floor == 6):
        c.fire()
    c.assign(Rider("b", 8, 9, 1.0), c.now)
    c.assign(Rider("c", 4, 0, 1.0), c.now)
    targets = []
    for _ in range(200):
        if c.t_end == math.inf:
            break
        if c.phase == CLOSING:
            c.fire()
            if c.phase == MOVING:
                targets.append(c.m_target)
            continue
        c.fire()
    assert targets[:3] == [8, 9, 4]
