"""Unit tests of the elevator rules (model.Elevator.step)."""
from elevator_sim.model import DOWN, IDLE, UP, Elevator, Passenger

F, S = 2, 8


def car(floor=0, cap=4):
    return Elevator(0, floor, cap, F, S)


def run_until_empty(e, limit=10_000):
    events = []
    for t in range(limit):
        ev = e.step(t)
        if ev:
            events.append(ev)
        if not e.has_work and e.door_left == 0 and e.moving_left == 0:
            break
    return events


def test_idle_car_does_nothing():
    e = car(3)
    for t in range(20):
        assert e.step(t) is None
    assert (e.floor, e.dir, e.moving_left, e.door_left) == (3, IDLE, 0, 0)


def test_single_trip_exact_timing():
    # pickup at tick 0 (doors 8 ticks) -> departure tick 9 -> 3 floors x 2 ticks -> arrival tick 15
    e = car(0)
    p = Passenger(0, 0, 0, 3)
    e.assign(p)
    events = run_until_empty(e)
    assert p.board_time == 0
    assert p.alight_time == (S + 1) + F * 3
    assert [(ev.floor, ev.boarded, ev.alighted) for ev in events] == [(0, [0], []), (3, [], [0])]
    assert e.floors_travelled == 3


def test_car_goes_to_pick_up_then_delivers():
    e = car(5)
    p = Passenger(0, 0, 2, 7)
    e.assign(p)
    run_until_empty(e)
    # leave (1) + 3 floors down + pickup stop (S+1) + leave (1) + 5 floors up - 1 (arrival tick label)
    assert p.board_time == 1 + 3 * F - 1
    assert p.alight_time == p.board_time + S + 1 + 5 * F


def test_capacity_is_respected():
    e = car(0, cap=1)
    a, b = Passenger(0, 0, 0, 4), Passenger(1, 0, 0, 2)
    e.assign(a)
    e.assign(b)
    ev = e.step(0)
    assert ev.boarded == [0] and e.load == 1 and [p.id for p in e.waiting] == [1]
    run_until_empty(e)
    assert a.alight_time is not None and b.alight_time is not None
    assert b.board_time > a.alight_time      # b had to wait for the second trip


def test_passes_floors_without_stopping():
    e = car(0)
    e.assign(Passenger(0, 0, 0, 9))
    events = run_until_empty(e)
    assert [ev.floor for ev in events] == [0, 9]


def test_scan_keeps_direction_while_targets_ahead():
    e = car(0)
    e.assign(Passenger(0, 0, 0, 6))
    e.step(0)                       # board at 0
    e.assign(Passenger(1, 1, 3, 1))  # someone at 3 who wants to go down
    floors = [ev.floor for ev in run_until_empty(e)]
    # goes up: picks up at 3, continues to 6 (drop 0), then comes back down to 1
    assert floors == [3, 6, 1]


def test_choose_direction_nearest_from_rest_and_tie_goes_up():
    e = car(5)
    e.assign(Passenger(0, 0, 7, 9))
    e.assign(Passenger(1, 0, 4, 0))
    assert e.choose_direction() == DOWN      # 4 is closer than 7
    e2 = car(5)
    e2.assign(Passenger(0, 0, 7, 9))
    e2.assign(Passenger(1, 0, 3, 0))
    assert e2.choose_direction() == UP       # tie -> up


def test_position_is_continuous_while_moving():
    e = car(0)
    e.assign(Passenger(0, 0, 4, 0))
    e.step(0)                        # departure
    assert e.moving_left == F and e.position == 0.0
    e.step(1)
    assert e.position == 0.5
    e.step(2)
    assert e.position == 1.0


def test_clone_is_independent():
    e = car(0)
    p = Passenger(0, 0, 0, 3)
    e.assign(p)
    c = e.clone()
    run_until_empty(c)
    assert p.board_time is None and e.waiting and e.floor == 0
