"""Request generator, contract CSV files and the command line."""
import json

import pytest

from elevator_sim.cli import main
from elevator_sim.generator import generate_requests
from elevator_sim.io_formats import OUTPUT_HEADER, REQUESTS_HEADER, read_requests, write_requests
from tests.conftest import ROOT, building_dict, elevator, make_cfg, make_run, req


def test_generator_is_reproducible_sorted_and_valid(main_cfg, main_run):
    a = generate_requests(main_cfg, main_run)
    assert a == generate_requests(main_cfg, main_run)
    assert a != generate_requests(main_cfg, main_run, seed=1)
    assert [(r.time_s, r.request_id) for r in a] == sorted((r.time_s, r.request_id) for r in a)
    assert len({r.request_id for r in a}) == len(a)
    for r in a:
        main_cfg.check_request(r)
        assert r.time_s == round(r.time_s, 2) and 0 <= r.time_s < main_run.traffic.duration_s
    # about 10/min for 20 min, 5/min, 10/min -> ~500 calls
    assert 400 < len(a) < 650


def test_generator_only_draws_served_trips():
    cfg = make_cfg([elevator("LOW", [0, 1, 2, 3]), elevator("HIGH", [0, 7, 8, 9])])
    run = make_run(traffic={"periods": [{"start_s": 0, "end_s": 600, "rate_per_minute": 30,
                                         "mix": {"up": 0.2, "down": 0.2, "inter": 0.6}}]})
    reqs = generate_requests(cfg, run)
    assert reqs and all(any(e.serves(r.src, r.dst) for e in cfg.building.elevators) for r in reqs)


def test_requests_csv_round_trip(tmp_path):
    reqs = [req("R1", 3.1, 0, 7), req("R2", 9.85, -1, 12)]
    write_requests(reqs, tmp_path / "r.csv")
    text = (tmp_path / "r.csv").read_text(encoding="utf-8")
    assert text.splitlines() == ["request_id,time_s,src,dst", "R1,3.10,0,7", "R2,9.85,-1,12"]
    assert read_requests(tmp_path / "r.csv") == reqs


@pytest.mark.parametrize("content, msg", [
    ("id,time,src,target\nR1,1,0,3\n", "header"),
    ("request_id,time_s,src,dst\nR1,x,0,3\n", "line 2"),
    ("request_id,time_s,src,dst\nR1,1,0\n", "4 values"),
    ("request_id,time_s,src,dst\nR1,-1,0,3\n", ">="),
    ("", "empty"),
])
def test_bad_request_files(tmp_path, content, msg):
    p = tmp_path / "r.csv"
    p.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError, match=msg):
        read_requests(p)


def test_headers_are_the_contract_ones():
    assert ",".join(REQUESTS_HEADER) == "request_id,time_s,src,dst"
    assert ",".join(OUTPUT_HEADER) == "request_id,time_s,src,dst,elevator_id,event,floor"


# ------------------------------------------------------------------- CLI
@pytest.fixture
def files(tmp_path):
    (tmp_path / "b.json").write_text(json.dumps(building_dict()), encoding="utf-8")
    run = json.loads((ROOT / "config" / "run.json").read_text(encoding="utf-8"))
    run["traffic"] = {"duration_s": 300, "periods": [{"start_s": 0, "end_s": 300, "rate_per_minute": 6}]}
    (tmp_path / "run.json").write_text(json.dumps(run), encoding="utf-8")
    return tmp_path


def test_cli_generate_simulate_compare_validate(files, capsys):
    b, r, q = str(files / "b.json"), str(files / "run.json"), str(files / "req.csv")
    assert main(["generate", "--config", b, "--run", r, "--out", q]) == 0
    out = str(files / "out.csv")
    assert main(["simulate", "--config", b, "--run", r, "--requests", q, "--out", out]) == 0
    assert (files / "out.csv").read_text().startswith("request_id,time_s,src,dst,elevator_id,event,floor")
    assert main(["compare", "--config", b, "--run", r, "--requests", q, "--out-dir", str(files / "cmp")]) == 0
    rows = json.loads((files / "cmp" / "comparison.json").read_text())
    assert [x["algorithm"] for x in rows] == ["round_robin", "nearest", "nearest_load", "eta_own", "eta"]
    assert main(["validate", "--config", b, "--requests", q, "--output", out]) == 0
    assert "valid contract config" in capsys.readouterr().out


def test_cli_errors_exit_with_2(files, capsys):
    bad = files / "bad.json"
    bad.write_text(json.dumps(building_dict(color="red")), encoding="utf-8")
    assert main(["generate", "--config", str(bad), "--run", str(files / "run.json")]) == 2
    assert "unknown key" in capsys.readouterr().err
    q = files / "bad.csv"
    q.write_text("request_id,time_s,src,dst\nR1,1,0,42\n", encoding="utf-8")
    assert main(["simulate", "--config", str(files / "b.json"), "--run", str(files / "run.json"),
                 "--requests", str(q), "--out", str(files / "o.csv")]) == 2
    assert "not a floor" in capsys.readouterr().err
    typo = files / "reqests.csv"                      # a mistyped path is an error, never a new file
    assert main(["simulate", "--config", str(files / "b.json"), "--run", str(files / "run.json"),
                 "--requests", str(typo)]) == 2
    assert "not found" in capsys.readouterr().err and not typo.exists()
    assert main(["validate", "--config", str(files / "b.json"), "--requests", str(typo)]) == 2
