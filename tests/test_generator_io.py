from elevator_sim.allocators import make_allocator
from elevator_sim.generator import generate_requests
from elevator_sim.io_formats import (OUTPUT_HEADER, REQUEST_HEADER, read_output, read_requests,
                                     write_output, write_requests)
from elevator_sim.simulator import simulate
from tests.conftest import make_cfg


def test_generator_is_reproducible_and_valid(cfg):
    a, b = generate_requests(cfg), generate_requests(cfg)
    assert a == b and len(a) > 0
    assert generate_requests(cfg, seed=999) != a
    assert [r.id for r in a] == list(range(len(a)))
    times = [r.time for r in a]
    assert times == sorted(times)
    for r in a:
        assert 0 <= r.time < cfg.traffic.duration
        assert 0 <= r.src < 10 and 0 <= r.dst < 10 and r.src != r.dst


def test_generator_rate_and_mix(default_cfg):
    reqs = generate_requests(default_cfg)
    morning = [r for r in reqs if r.time < 1200]
    evening = [r for r in reqs if r.time >= 2400]
    # 10 calls/min for 20 min = 200 expected (Poisson: +-3 sigma ~ 42)
    assert 150 < len(morning) < 250
    assert sum(r.src == 0 for r in morning) / len(morning) > 0.75     # up-peak from the lobby
    assert sum(r.dst == 0 for r in evening) / len(evening) > 0.75     # down-peak to the lobby


def test_zero_rate_gives_no_requests():
    cfg = make_cfg(traffic={"periods": [{"start": 0, "end": 600, "rate_per_minute": 0, "mix": {"up": 1}}]})
    assert generate_requests(cfg) == []


def test_request_csv_roundtrip(cfg, tmp_path):
    reqs = generate_requests(cfg)
    path = tmp_path / "r.csv"
    write_requests(reqs, path)
    assert path.read_text().splitlines()[0] == ",".join(REQUEST_HEADER)
    assert read_requests(path) == reqs


def test_output_csv_has_calls_and_stops(cfg, tmp_path):
    reqs = generate_requests(cfg)
    res = simulate(cfg, reqs, make_allocator("eta", cfg), record_frames=False)
    path = tmp_path / "out.csv"
    write_output(res, path)
    rows = read_output(path)
    assert list(rows[0].keys()) == OUTPUT_HEADER
    calls = [r for r in rows if r["type"] == "CALL"]
    stops = [r for r in rows if r["type"] == "STOP"]
    assert len(calls) == len(reqs) and len(stops) == len(res.stops)
    # same first columns as the request list + an elevator for every call
    for r, c in zip(reqs, calls):
        assert (int(c["id"]), int(c["time"]), int(c["src"]), int(c["target"])) == (r.id, r.time, r.src, r.dst)
        assert 0 <= int(c["elevator"]) < cfg.elevators.count
    assert [int(r["time"]) for r in rows] == sorted(int(r["time"]) for r in rows)
