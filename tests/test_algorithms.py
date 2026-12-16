"""Algorithms behind the contract interface: choices, eligibility, twin, resync."""
import pytest

from elevator_sim.algorithms import (EtaInsertion, EtaOracle, EtaOwn, Nearest, NearestLoad, PHANTOM, RoundRobin,
                                     make_algorithm, predict)
from elevator_sim.car import MOVING, OPEN, Rider
from elevator_sim.contract import ContractError, ElevatorState
from elevator_sim.generator import generate_requests
from elevator_sim.simulator import simulate
from tests.conftest import elevator, make_cfg, make_run, req


def configured(cls, cfg=None):
    alg = cls()
    alg.configure(cfg or make_cfg())
    return alg


def test_request_before_configuration_is_an_error():
    with pytest.raises(ContractError, match="before the configuration"):
        EtaInsertion().on_request(req("R1", 0, 0, 5))


def test_unknown_elevator_in_state_is_an_error():
    alg = configured(EtaInsertion)
    with pytest.raises(ContractError, match="unknown elevator"):
        alg.on_state(ElevatorState("Z", 0.0, 0, ()))


@pytest.mark.parametrize("cls", [RoundRobin, Nearest, NearestLoad, EtaOwn, EtaInsertion])
def test_only_eligible_cars_are_chosen(cls):
    cfg = make_cfg([elevator("LOW", [0, 1, 2, 3]), elevator("HIGH", [0, 7, 8, 9])])
    alg = configured(cls, cfg)
    for i in range(6):
        assert alg.on_request(req(f"H{i}", i, 0, 8)).elevator_id == "HIGH"
        assert alg.on_request(req(f"L{i}", i, 0, 2)).elevator_id == "LOW"


def test_round_robin_cycles():
    alg = configured(RoundRobin)
    assert [alg.on_request(req(f"R{i}", i, 0, 5)).elevator_id for i in range(4)] == ["A", "B", "A", "B"]


def test_eta_prefers_the_car_already_there():
    cfg = make_cfg([elevator("A", initial_floor=0), elevator("B", initial_floor=8)])
    alg = configured(EtaInsertion, cfg)
    assert alg.on_request(req("R1", 0, 8, 0)).elevator_id == "B"
    assert alg.on_request(req("R2", 0, 0, 3)).elevator_id == "A"


def test_eta_counts_the_delay_imposed_on_others():
    """Car A is boarding 3 riders for floor 9 at the lobby, B is idle on floor 5.
    A new rider 0->1 gets there sooner with A (12.8 s vs 19.3 s), but would
    delay the 3 others by a stop: eta counts that and sends B; eta_own (own trip
    only) picks A."""
    cfg = make_cfg([elevator("A"), elevator("B", initial_floor=5)])
    eta, own = configured(EtaInsertion, cfg), configured(EtaOwn, cfg)
    for alg in (eta, own):
        for i in range(3):
            alg.commit(req(f"X{i}", 0, 0, 9), alg.by_id["A"])
    assert eta.on_request(req("N", 2.5, 0, 1)).elevator_id == "B"
    assert own.on_request(req("N", 2.5, 0, 1)).elevator_id == "A"


def test_prediction_is_exact_without_randomness():
    cfg = make_cfg([elevator("A")])
    alg = configured(EtaInsertion, cfg)
    alg.commit(req("R1", 0, 0, 5), alg.by_id["A"])
    total, _ = predict(alg.by_id["A"])
    run = make_run()
    res = simulate(cfg, run, [req("R1", 0, 0, 5)], make_algorithm("eta"))
    drop = [r.time_s for r in res.rows if r.event == "DROPOFF"][0]
    assert total == pytest.approx(drop)


def test_twin_never_needs_resync_when_boarding_is_deterministic():
    """std = 0: the simulator and the algorithm's twin follow the same rules
    with the same numbers, so every ElevatorState matches the twin exactly."""
    cfg = make_cfg([elevator("A"), elevator("B", initial_floor=5)])
    run = make_run(traffic={"periods": [{"start_s": 0, "end_s": 600, "rate_per_minute": 12}]})
    reqs = generate_requests(cfg, run)
    for name in ("eta", "nearest_load"):
        alg = make_algorithm(name)
        simulate(cfg, run, reqs, alg)
        assert alg.stats()["resyncs"] == 0, name


def test_resync_rebuilds_the_twin_from_a_report():
    alg = configured(EtaInsertion)
    a = alg.by_id["A"]
    alg.commit(req("R1", 0, 0, 5), a)        # waiting at 0
    alg.commit(req("R2", 0, 3, 7), a)        # waiting at 3
    # the report says: at floor 4, going to 5 then 7 then 2 -> R1 on board, R2 on
    # board (its pick-up floor 3 left the queue), and floor 2 is unexplained
    alg.on_state(ElevatorState("A", 1.0, 4, (5, 7, 2)))
    assert alg.resyncs == 1
    assert {r.rid for r in a.onboard} == {"R1", "R2", PHANTOM}
    assert [r.dst for r in a.onboard if r.rid == PHANTOM] == [2]
    assert a.waiting == [] and a.floor == 4 and a.m_target == 5


def test_resync_keeps_a_moving_twin_moving():
    alg = configured(EtaInsertion)
    a = alg.by_id["A"]
    alg.commit(req("R1", 0, 0, 9), a)
    a.advance(8.0)                                   # doors done, moving up to 9
    assert a.phase == MOVING
    _, v = a._sv(8.0)
    # the real car is a little behind (last floor passed: 1) and has an extra stop at 6
    alg.on_state(ElevatorState("A", 8.0, 1, (6, 9)))
    assert alg.resyncs == 1
    assert a.phase == MOVING and a.m_x0 == 1.0 and a.m_target == 6 and a.m_v0 == v > 0


def test_resync_lets_doors_on_the_reported_floor_finish():
    alg = configured(EtaInsertion)
    a = alg.by_id["A"]
    alg.commit(req("R1", 0, 0, 9), a)
    a.advance(2.5)
    assert a.phase == OPEN
    t_end = a.t_end
    alg.on_state(ElevatorState("A", 2.5, 0, (4, 9)))  # unknown stop at 4: a phantom, doors untouched
    assert alg.resyncs == 1 and a.phase == OPEN and a.t_end == t_end


def test_oracle_reads_the_real_cars_without_changing_them(cfg, run):
    reqs = generate_requests(cfg, run)
    base = simulate(cfg, run, reqs, EtaInsertion())
    orc = simulate(cfg, run, reqs, EtaOracle())
    assert orc.metrics.delivered == base.metrics.delivered == len(reqs)
    assert len(orc.rows) == 3 * len(reqs)


def test_empty_report_on_another_floor_moves_the_idle_twin():
    alg = configured(EtaInsertion)
    alg.on_state(ElevatorState("B", 3.0, 6, ()))
    assert alg.by_id["B"].floor == 6 and alg.resyncs == 1
    alg.on_state(ElevatorState("B", 4.0, 6, ()))
    assert alg.resyncs == 1


def test_phantom_riders_count_in_the_cost():
    cfg = make_cfg([elevator("A"), elevator("B")])
    alg = configured(EtaInsertion, cfg)
    alg.on_state(ElevatorState("A", 0.0, 0, (9, 1, 2, 3)))   # A busy with unknown stops
    assert alg.on_request(req("N", 0.0, 0, 5)).elevator_id == "B"


def test_unknown_algorithm_name():
    with pytest.raises(ValueError, match="unknown algorithm"):
        make_algorithm("magic")
