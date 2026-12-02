"""End-to-end tests of the command line (python -m elevator_sim ...)."""
import json
import socket

from elevator_sim.cli import main
from elevator_sim.io_formats import read_output, read_requests
from tests.conftest import BASE


def write_cfg(tmp_path, **esp):
    data = json.loads(json.dumps(BASE))
    data["esp"] = {"port": 1, **esp}
    path = tmp_path / "cfg.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_generate_simulate_compare(tmp_path):
    cfg = write_cfg(tmp_path)
    reqs = tmp_path / "r.csv"
    assert main(["generate", "--config", str(cfg), "--out", str(reqs)]) == 0
    n = len(read_requests(reqs))
    out = tmp_path / "o.csv"
    assert main(["simulate", "--config", str(cfg), "--requests", str(reqs), "--out", str(out),
                 "--allocator", "nearest_load"]) == 0
    assert sum(r["type"] == "CALL" for r in read_output(out)) == n
    assert main(["compare", "--config", str(cfg), "--requests", str(reqs),
                 "--out-dir", str(tmp_path / "cmp")]) == 0
    rows = json.loads((tmp_path / "cmp" / "comparison.json").read_text())
    assert {r["allocator"] for r in rows} == {"round_robin", "nearest", "nearest_load", "eta_own", "eta"}


def test_errors_are_reported_without_traceback(tmp_path, capsys):
    assert main(["simulate", "--config", str(tmp_path / "missing.json")]) == 2
    assert "error: config file not found" in capsys.readouterr().err
    bad = tmp_path / "bad.json"
    bad.write_text('{"building": {"floors": "20"}}', encoding="utf-8")
    assert main(["simulate", "--config", str(bad)]) == 2
    assert "building.floors must be of type int" in capsys.readouterr().err


def test_ping_unreachable_esp(tmp_path, capsys):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    cfg = write_cfg(tmp_path, port=port, timeout_s=0.3, retries=0)
    assert main(["ping", "--config", str(cfg)]) == 2
    assert "unreachable" in capsys.readouterr().err


def test_bad_requests_csv_is_reported(tmp_path, capsys):
    cfg = write_cfg(tmp_path)
    no_target = tmp_path / "a.csv"
    no_target.write_text("id,time,src\n0,1,0\n", encoding="utf-8")
    assert main(["simulate", "--config", str(cfg), "--requests", str(no_target)]) == 2
    assert "missing column(s) ['target']" in capsys.readouterr().err
    bad_value = tmp_path / "b.csv"
    bad_value.write_text("id,time,src,target\n0,1,0,3\n1,two,0,4\n", encoding="utf-8")
    assert main(["simulate", "--config", str(cfg), "--requests", str(bad_value)]) == 2
    assert "line 3" in capsys.readouterr().err
