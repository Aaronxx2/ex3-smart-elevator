"""Simulator: contract output, metrics, re-requests, validation, determinism."""
import pytest

from elevator_sim.algorithms import Algorithm, make_algorithm
from elevator_sim.contract import Response
from elevator_sim.generator import generate_requests
from elevator_sim.io_formats import metrics_from_output, read_output, write_output
from elevator_sim.simulator import AllocationError, simulate
from tests.conftest import elevator, make_cfg, make_run, req


@pytest.fixture
def busy():
    # cars large enough that no algorithm ever fills one (no re-request)
    cfg = make_cfg([elevator("A", max_persons=13, max_weight_kg=1000),
                    elevator("B", max_persons=13, max_weight_kg=1000)])
    run = make_run(traffic={"periods": [{"start_s": 0, "end_s": 600, "rate_per_minute": 10}]})
    return cfg, run, generate_requests(cfg, run)


@pytest.mark.parametrize("name", ["round_robin", "nearest", "nearest_load", "eta_own", "eta"])
def test_every_passenger_arrives_with_three_consistent_rows(busy, name):
    cfg, run, reqs = busy
    res = simulate(cfg, run, reqs, make_algorithm(name))
    assert res.metrics.delivered == len(reqs) and res.metrics.re_requests == 0
    by_id = {}
    for row in res.rows:
        by_id.setdefault(row.request_id, []).append(row)
    assert set(by_id) == {r.request_id for r in reqs}
    for r in reqs:
        a, p, d = by_id[r.request_id]
        assert (a.event, p.event, d.event) == ("ASSIGN", "PICKUP", "DROPOFF")
        assert a.time_s == r.time_s <= p.time_s < d.time_s
        assert a.floor == p.floor == r.src and d.floor == r.dst
        assert a.elevator_id == p.elevator_id == d.elevator_id
        assert cfg.elevator(a.elevator_id).serves(r.src, r.dst)
    times = [row.time_s for row in res.rows]
    assert times == sorted(times)                       # chronological file


def test_metrics_can_be_recomputed_from_the_output_file(busy, tmp_path):
    cfg, run, reqs = busy
    res = simulate(cfg, run, reqs, make_algorithm("eta"))
    write_output(res, tmp_path / "out.csv")
    m = metrics_from_output(read_output(tmp_path / "out.csv"))
    assert m["delivered"] == res.metrics.delivered
    assert m["avg_journey"] == pytest.approx(res.metrics.avg_journey, abs=0.01)
    assert m["avg_wait"] == pytest.approx(res.metrics.avg_wait, abs=0.01)


def test_runs_are_reproducible(busy):
    cfg, run, reqs = busy
    a = simulate(cfg, run, reqs, make_algorithm("eta")).rows
    b = simulate(cfg, run, reqs, make_algorithm("eta")).rows
    assert a == b


def test_boarding_times_come_from_the_seed():
    """Random boarding times change the timeline, the seed fixes them."""
    elevs = [elevator("A", boarding_time_s={"mean": 1.0, "std": 0.5, "min": 0.2})]
    run = make_run()
    reqs = [req("R1", 0, 0, 5)]
    drops = {}
    for seed in (1, 2):
        d = make_cfg(elevs).raw | {"seed": seed}
        from elevator_sim.contract import SimulationConfig
        cfg = SimulationConfig.from_dict(d)
        drops[seed] = [r.time_s for r in simulate(cfg, run, reqs, make_algorithm("eta")).rows][-1]
        again = [r.time_s for r in simulate(cfg, run, reqs, make_algorithm("eta")).rows][-1]
        assert again == drops[seed]
    assert drops[1] != drops[2]


def test_full_car_makes_the_rider_call_again():
    cfg = make_cfg([elevator("A", max_persons=1, max_weight_kg=1000)])
    reqs = [req("R1", 0, 0, 5), req("R2", 0, 0, 6)]
    res = simulate(cfg, make_run(), reqs, make_algorithm("eta"))
    ids = [(r.request_id, r.event) for r in res.rows]
    assert ("R2", "ASSIGN") in ids and ("R2", "PICKUP") not in ids
    assert ("R2-r2", "ASSIGN") in ids and ("R2-r2", "DROPOFF") in ids
    assert res.metrics.re_requests == 1 and res.metrics.delivered == 2
    trip = {t.request_id: t for t in res.trips}["R2"]
    assert trip.t_call == 0.0 and trip.journey > 0          # journey counted from the first call
    m = metrics_from_output([r.__dict__ for r in res.rows])
    assert m["delivered"] == 2 and m["avg_journey"] == pytest.approx(res.metrics.avg_journey, abs=0.01)


@pytest.mark.parametrize("reqs, msg", [
    ([req("R1", 5, 0, 3), req("R2", 1, 0, 4)], "sorted"),
    ([req("R1", 1, 0, 3), req("R1", 2, 0, 4)], "duplicate"),
    ([req("R1", 1, 0, 0)], "both"),
    ([req("R1", 1, 0, 12)], "not a floor"),
])
def test_invalid_request_lists(cfg, run, reqs, msg):
    with pytest.raises(ValueError, match=msg):
        simulate(cfg, run, reqs, make_algorithm("eta"))


def test_ties_in_time_are_ordered_by_request_id(cfg, run):
    simulate(cfg, run, [req("R1", 1, 0, 3), req("R2", 1, 0, 4)], make_algorithm("eta"))
    with pytest.raises(ValueError, match="sorted"):
        simulate(cfg, run, [req("R2", 1, 0, 3), req("R1", 1, 0, 4)], make_algorithm("eta"))


class BadAlgorithm(Algorithm):
    name = "bad"

    def __init__(self, answer):
        self.answer = answer

    def configure(self, cfg):
        pass

    def on_state(self, s):
        pass

    def on_request(self, r):
        return Response(r.request_id, self.answer)


@pytest.mark.parametrize("answer, msg", [("Z", "unknown elevator"), ("LOW", "does not stop")])
def test_a_contract_breaking_answer_is_refused(answer, msg):
    cfg = make_cfg([elevator("LOW", [0, 1, 2]), elevator("ALL")])
    with pytest.raises(AllocationError, match=msg):
        simulate(cfg, make_run(), [req("R1", 0, 0, 9)], BadAlgorithm(answer))


def test_drain_limit_reports_undelivered(cfg):
    run = make_run(simulation={"max_drain_s": 3.0})
    res = simulate(cfg, run, [req("R1", 0, 0, 9)], make_algorithm("eta"))
    assert res.metrics.undelivered == 1


def test_frames_for_the_gui(busy):
    cfg, run, reqs = busy
    res = simulate(cfg, run, reqs[:20], make_algorithm("eta"), record_frames=True)
    ts = [f.t for f in res.frames]
    assert ts == sorted(ts) and ts[1] - ts[0] == run.simulation.frame_interval_s
    lo, hi = cfg.building.floors.lowest, cfg.building.floors.highest
    assert all(lo <= p <= hi for f in res.frames for p in f.positions)


def test_main_scenario_ranking(main_cfg, main_run):
    reqs = generate_requests(main_cfg, main_run)
    j = {n: simulate(main_cfg, main_run, reqs, make_algorithm(n)).metrics.avg_journey
         for n in ("round_robin", "nearest", "nearest_load", "eta")}
    assert j["eta"] < j["nearest_load"] < j["nearest"] < j["round_robin"]
