"""System-level invariants of a full simulation, for every allocator."""
import pytest

from elevator_sim.allocators import LOCAL_ALLOCATORS, make_allocator
from elevator_sim.generator import generate_requests
from elevator_sim.model import Request
from elevator_sim.simulator import simulate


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


def test_eta_beats_the_baselines(default_cfg):
    reqs = generate_requests(default_cfg)
    avg = {n: simulate(default_cfg, reqs, make_allocator(n, default_cfg), record_frames=False).metrics.avg_journey
           for n in LOCAL_ALLOCATORS}
    assert avg["eta"] < avg["nearest"] and avg["eta"] < avg["round_robin"]


def test_simulation_is_deterministic(cfg):
    reqs = generate_requests(cfg)
    a = simulate(cfg, reqs, make_allocator("eta", cfg)).metrics
    b = simulate(cfg, reqs, make_allocator("eta", cfg)).metrics
    a.allocation_ms_avg = b.allocation_ms_avg = 0
    assert a == b
