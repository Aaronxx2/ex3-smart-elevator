"""System-level invariants of a full simulation, for every allocator."""
import pytest

from elevator_sim.allocators import Allocator, Decision, LOCAL_ALLOCATORS, make_allocator
from elevator_sim.generator import generate_requests
from elevator_sim.model import Request
from elevator_sim.simulator import AllocationError, simulate
from tests.conftest import make_cfg


@pytest.mark.parametrize("name", list(LOCAL_ALLOCATORS))
def test_invariants(cfg, name):
    reqs = generate_requests(cfg)
    res = simulate(cfg, reqs, make_allocator(name, cfg))
    m = res.metrics
    assert m.delivered == m.requests == len(reqs)
    boarded, alighted = {}, {}
    for s in res.stops:
        for pid in s.boarded:
            assert pid not in boarded
            boarded[pid] = s
        for pid in s.alighted:
            assert pid not in alighted
            alighted[pid] = s
    for p in res.passengers:
        assert p.time <= p.board_time < p.alight_time
        assert boarded[p.id].floor == p.src and alighted[p.id].floor == p.dst
        assert boarded[p.id].elevator == alighted[p.id].elevator == p.elevator
    for f in res.frames:
        assert all(0 <= load <= cfg.elevators.capacity for load in f.loads)
        assert all(0 <= pos <= cfg.building.floors - 1 for pos in f.positions)
    assert m.total_journey == sum(p.journey_time for p in res.passengers)


def test_empty_request_list(cfg):
    res = simulate(cfg, [], make_allocator("eta", cfg))
    assert res.metrics.requests == 0 and res.stops == []


def test_invalid_request_is_rejected(cfg):
    with pytest.raises(ValueError):
        simulate(cfg, [Request(0, 0, 3, 3)], make_allocator("eta", cfg))


def test_simultaneous_calls(cfg):
    reqs = [Request(i, 5, 0, 9) for i in range(6)]
    res = simulate(cfg, reqs, make_allocator("eta", cfg))
    assert res.metrics.delivered == 6


@pytest.mark.parametrize("seed", [42, 43, 44])
def test_eta_beats_the_baselines(default_cfg, seed):
    reqs = generate_requests(default_cfg, seed=seed)
    avg = {n: simulate(default_cfg, reqs, make_allocator(n, default_cfg), record_frames=False).metrics.avg_journey
           for n in LOCAL_ALLOCATORS}
    assert avg["eta"] == min(avg.values())


def test_simulation_is_deterministic(cfg):
    reqs = generate_requests(cfg)
    a = simulate(cfg, reqs, make_allocator("eta", cfg)).metrics
    b = simulate(cfg, reqs, make_allocator("eta", cfg)).metrics
    a.allocation_ms_avg = b.allocation_ms_avg = 0
    assert a == b


# ---------------------------------------------------------------- regressions
def test_negative_time_is_rejected_instead_of_dropping_everything(cfg):
    """Review bug 1: a request at t=-1 used to block the request index forever,
    silently simulating 0 requests."""
    with pytest.raises(ValueError, match="time must be >= 0"):
        simulate(cfg, [Request(0, -1, 0, 3), Request(1, 5, 0, 4)], make_allocator("eta", cfg))


def test_duplicate_ids_are_rejected(cfg):
    with pytest.raises(ValueError, match="duplicate"):
        simulate(cfg, [Request(0, 1, 0, 3), Request(0, 5, 0, 4)], make_allocator("eta", cfg))


def test_metrics_count_input_requests_and_undelivered():
    cfg = make_cfg(simulation={"max_drain_time": 5})
    m = simulate(cfg, [Request(0, 0, 0, 9), Request(1, 0, 5, 0)], make_allocator("eta", cfg)).metrics
    assert m.requests == 2
    assert m.delivered + m.undelivered == 2 and m.undelivered > 0


def test_non_chronological_ids_are_processed_in_time_order(cfg):
    reqs = [Request(7, 10, 0, 3), Request(2, 3, 0, 5), Request(5, 3, 4, 0)]
    res = simulate(cfg, reqs, make_allocator("eta", cfg))
    assert [p.id for p in res.passengers] == [2, 5, 7]
    assert res.metrics.delivered == 3


class _BadAllocator(Allocator):
    name = "bad"

    def allocate(self, request, elevators, now):
        return Decision(99, 0)


def test_allocator_answer_is_validated(cfg):
    with pytest.raises(AllocationError, match="car 99"):
        simulate(cfg, [Request(0, 0, 0, 3)], _BadAllocator())


def test_ablation_eta_own_ignores_the_delay_to_others():
    """eta_own only looks at the newcomer, so it may delay people already
    assigned; eta accounts for them. Both use the same exact predictor."""
    from elevator_sim.allocators import EtaInsertionAllocator, EtaOwnJourneyAllocator
    from elevator_sim.model import Elevator, Passenger
    busy = Elevator(0, 0, 4, 2, 8)
    for i in range(3):
        busy.assign(Passenger(i, 0, 0, 9))
    far = Elevator(1, 6, 4, 2, 8)
    r = Request(10, 0, 0, 2)
    own = EtaOwnJourneyAllocator(2, 8, 10)
    full = EtaInsertionAllocator(2, 8, 10)
    assert own.allocate(r, [busy, far], 0).elevator == 0      # fastest for the newcomer
    assert full.allocate(r, [busy, far], 0).elevator == 1     # but delays 3 people by a stop
