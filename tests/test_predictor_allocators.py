"""The ETA predictor must be *exact*, and the allocators must behave as designed."""
import random

from elevator_sim.allocators import (EtaInsertionAllocator, NearestCarAllocator,
                                     RoundRobinAllocator, make_allocator)
from elevator_sim.generator import generate_requests
from elevator_sim.model import Elevator, Passenger, Request
from elevator_sim.predictor import predict_alight_sum, predict_alight_times
from elevator_sim.simulator import Simulator


def test_prediction_equals_reality_on_random_states(cfg):
    """Freeze random simulation states, stop sending calls, compare with prediction."""
    reqs = generate_requests(cfg)
    rng = random.Random(1)
    checked = 0
    for cut in rng.sample(range(30, 500), 8):
        early = [r for r in reqs if r.time < cut]
        sim = Simulator(cfg, early, make_allocator("eta", cfg), record_frames=False)
        # run manually up to `cut`, then predict, then let it finish
        cars = sim.building.elevators
        by_id = {e.id: e for e in cars}
        i = 0
        for t in range(cut):
            while i < len(early) and early[i].time == t:
                d = sim.allocator.allocate(early[i], cars, t)
                p = Passenger.from_request(early[i])
                by_id[d.elevator].assign(p)
                sim.passengers.append(p)
                i += 1
            for e in cars:
                e.step(t)
        predicted = {}
        sums = {}
        for e in cars:
            predicted.update({pid: cut + dt for pid, dt in predict_alight_times(e).items()})
            sums[e.id] = predict_alight_sum(e)
        t = cut
        while any(e.has_work for e in cars):
            for e in cars:
                e.step(t)
            t += 1
        # passengers still in the system at `cut` (waiting or riding)
        actual = {p.id: p.alight_time for p in sim.passengers if p.alight_time >= cut}
        checked += len(actual)
        for pid, at in actual.items():
            assert predicted[pid] == at, f"cut={cut} passenger {pid}"
        for e in cars:
            mine = [p.alight_time - cut for p in sim.passengers if p.elevator == e.id and p.alight_time >= cut]
            assert sums[e.id] == sum(mine)
    assert checked > 10, "the cuts should catch passengers in the system"


def test_marginal_cost_of_idle_car_is_own_journey(cfg):
    a = EtaInsertionAllocator(2, 8, 10)
    e = Elevator(0, 0, 4, 2, 8)
    assert a.marginal_cost(e, Request(0, 0, 0, 3)) == 9 + 6


def test_eta_prefers_the_car_already_on_the_floor():
    cars = [Elevator(0, 9, 4, 2, 8), Elevator(1, 0, 4, 2, 8)]
    d = EtaInsertionAllocator(2, 8, 10).allocate(Request(0, 0, 0, 5), cars, 0)
    assert d.elevator == 1


def test_eta_groups_passengers_with_the_same_destination():
    """Destination dispatch: a 2nd person lobby->7 should join the car that already
    goes lobby->7 (it costs no extra stop), not the other idle car."""
    cars = [Elevator(0, 0, 4, 2, 8), Elevator(1, 0, 4, 2, 8)]
    alloc = EtaInsertionAllocator(2, 8, 10)
    first = alloc.allocate(Request(0, 0, 0, 7), cars, 0)
    p = Passenger(0, 0, 0, 7)
    cars[first.elevator].assign(p)
    second = alloc.allocate(Request(1, 0, 0, 7), cars, 0)
    assert second.elevator == first.elevator


def test_eta_avoids_a_full_car():
    full = Elevator(0, 0, 1, 2, 8)
    full.assign(Passenger(0, 0, 0, 9))
    other = Elevator(1, 3, 1, 2, 8)
    d = EtaInsertionAllocator(2, 8, 10).allocate(Request(1, 0, 0, 5), [full, other], 0)
    assert d.elevator == 1


def test_nearest_car_and_round_robin():
    cars = [Elevator(0, 8, 4, 2, 8), Elevator(1, 2, 4, 2, 8)]
    assert NearestCarAllocator(2, 8, 10).allocate(Request(0, 0, 3, 0), cars, 0).elevator == 1
    rr = RoundRobinAllocator()
    assert [rr.allocate(Request(i, 0, 0, 1), cars, 0).elevator for i in range(4)] == [0, 1, 0, 1]
