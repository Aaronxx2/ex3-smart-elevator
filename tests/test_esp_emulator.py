"""Software-in-the-loop tests with the ESP32 emulator.

The emulator is built with g++ from the *firmware's* algorithm sources
(esp32/firmware/lib/allocator) and serves the same line protocol as the board.
It checks the C++ port and the PC <-> ESP link, not the ESP32 hardware (that
one is checked by hand, see docs/06_testing_strategy.md). Skipped without g++.
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time

import pytest

from elevator_sim import protocol
from elevator_sim.algorithms import make_algorithm
from elevator_sim.contract import SimulationConfig
from elevator_sim.generator import generate_requests
from elevator_sim.protocol import ProtocolError
from elevator_sim.simulator import simulate
from tests.conftest import ROOT, building_dict, elevator, make_cfg, make_run

LIB = ROOT / "esp32" / "firmware" / "lib" / "allocator"
SOURCES = ["json.cpp", "contract.cpp", "car.cpp", "dispatcher.cpp"]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def emulator_exe(tmp_path_factory):
    if shutil.which("g++") is None:
        if os.environ.get("REQUIRE_EMULATOR"):          # set in CI: never skip silently
            pytest.fail("g++ not installed but REQUIRE_EMULATOR is set")
        pytest.skip("g++ not installed")
    exe = tmp_path_factory.mktemp("emu") / ("esp_emulator" + (".exe" if sys.platform == "win32" else ""))
    cmd = ["g++", "-std=c++17", "-O2", "-ffp-contract=off", "-Wall", "-Wextra", "-Werror", f"-I{LIB}",
           str(ROOT / "esp32" / "emulator" / "esp_emulator.cpp")] + [str(LIB / s) for s in SOURCES]
    cmd += ["-o", str(exe)] + (["-static", "-lws2_32"] if sys.platform == "win32" else ["-lpthread"])
    subprocess.run(cmd, check=True)
    return exe


def start_emulator(exe, port):
    proc = subprocess.Popen([str(exe), "--port", str(port), "--quiet"], stdout=subprocess.DEVNULL)
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            pytest.fail(f"emulator exited with code {proc.returncode}")
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            return proc
        except OSError:
            time.sleep(0.05)
    proc.kill()
    pytest.fail("emulator did not start")


def stop(proc):
    proc.kill()
    proc.wait(timeout=5)


@pytest.fixture
def emulator(emulator_exe):
    port = free_port()
    proc = start_emulator(emulator_exe, port)
    yield port
    stop(proc)


def remote_run(port, **esp):
    return make_run(esp={"port": port, "timeout_s": 5.0, **esp})


class Raw:
    """Line-by-line conversation with the emulator."""

    def __init__(self, port):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=5)
        self.f = self.sock.makefile("rb")

    def __call__(self, line) -> str:
        if not isinstance(line, str):
            line = protocol.dumps(line)
        self.sock.sendall(line.encode() + b"\n")
        return self.f.readline().decode().strip()

    def close(self):
        self.sock.close()


# ------------------------------------------------------------------ parity
def parity_cases():
    noisy = [elevator("A", boarding_time_s={"mean": 1.2, "std": 0.4, "min": 0.3}),
             elevator("B", [0, 5, 6, 7, 8, 9], initial_floor=5, max_speed_floors_per_s=1.6,
                      boarding_time_s={"mean": 1.0, "std": 0.3, "min": 0.4}),
             elevator("C", max_persons=2, max_weight_kg=200)]
    return [
        ("main building", SimulationConfig.load(ROOT / "config" / "building.json"), make_run().traffic, 1),
        ("contract example", SimulationConfig.load(ROOT / "contract" / "example.config.json"), None, 2),
        ("random boarding, skip floors, tiny car", SimulationConfig.from_dict(building_dict(noisy)), None, 3),
    ]


@pytest.mark.parametrize("name, cfg, _traffic, seed", parity_cases(), ids=lambda x: x if isinstance(x, str) else "")
def test_esp_decisions_identical_to_python(emulator, name, cfg, _traffic, seed):
    """Same messages in -> same Responses out, bit for bit, including the twin
    re-alignments (random boarding) and re-requests (full car)."""
    run = remote_run(emulator, fallback=False)
    run.traffic.periods[0].rate_per_minute = 14
    reqs = generate_requests(cfg, run, seed)
    remote = make_algorithm("remote", run)
    try:
        r = simulate(cfg, run, reqs, remote)
    finally:
        remote.close()
    local = simulate(cfg, run, reqs, make_algorithm("eta"))
    assert r.rows == local.rows
    st = remote.stats()
    assert st["fallbacks"] == 0 and st["over_limit"] == 0 and st["round_trips"] == local.metrics.requests + local.metrics.re_requests


# ----------------------------------------------------------- protocol
def test_protocol_conversation(emulator):
    raw = Raw(emulator)
    try:
        assert raw("PING").startswith("PONG esp32-elevator-allocator/")
        assert raw({"request_id": "R1", "time_s": 0, "src": 0, "dst": 3}).startswith("ERR not configured")
        cfg = building_dict([elevator("A"), elevator("HIGH", [0, 8, 9])])
        assert raw(cfg) == "OK"
        assert raw({"elevator_id": "A", "time_s": 0, "floor": 0, "queue": []}) == "OK"
        assert json.loads(raw({"request_id": "R1", "time_s": 0.5, "src": 0, "dst": 3})) == \
            {"request_id": "R1", "elevator_id": "A"}
        assert json.loads(raw({"request_id": "R2", "time_s": 0.5, "src": 0, "dst": 9}))["elevator_id"] in ("A", "HIGH")
        assert raw("STATS").startswith("STATS ")
    finally:
        raw.close()


@pytest.mark.parametrize("line, err", [
    ("{", "bad JSON"),
    ("[1,2]", "expected a JSON object"),
    ('{"request_id":"R9","time_s":1,"src":0,"dst":3,"vip":true}', "unknown key"),
    ('{"request_id":"R9","time_s":-1,"src":0,"dst":3}', ">="),
    ('{"request_id":"R9","time_s":1,"src":0,"dst":3.5}', "integer"),
    ('{"request_id":"R9","time_s":1,"src":0,"dst":0}', "equal"),
    ('{"request_id":"R9","time_s":1,"src":1,"dst":15}', "no elevator"),
    ('{"elevator_id":"Z","time_s":1,"floor":0,"queue":[]}', "unknown elevator"),
    ('{"elevator_id":"A","time_s":1,"floor":0,"queue":[1,"x"]}', "integer"),
    ('{"seed":1,"building":{"name":"x","floors":{"min":3,"max":1},"elevators":[]}}', "max must be >= min"),
    ("HELLO", "unknown command"),
])
def test_malformed_messages_get_err_and_the_state_survives(emulator, line, err):
    raw = Raw(emulator)
    try:
        assert raw(building_dict([elevator("A"), elevator("HIGH", [0, 8, 9])])) == "OK"
        reply = raw(line)
        assert reply.startswith("ERR") and err in reply
        assert json.loads(raw({"request_id": "OK1", "time_s": 2, "src": 0, "dst": 3}))["elevator_id"] == "A"
    finally:
        raw.close()


def test_invalid_config_rules_are_refused(emulator):
    raw = Raw(emulator)
    try:
        for d, err in [
            (building_dict([elevator("A"), elevator("A")]), "duplicate"),
            (building_dict([elevator("A", {"min": 0, "max": 15})]), "outside"),
            (building_dict([elevator("A", [0, 5], initial_floor=3)]), "initial_floor"),
            (building_dict([elevator("A", boarding_time_s={"mean": 1, "std": 0, "min": 2})]), "min > mean"),
            ({**building_dict(), "extra": 1}, "unknown key"),
        ]:
            reply = raw(d)
            assert reply.startswith("ERR") and err in reply, (err, reply)
    finally:
        raw.close()


def test_over_long_line_is_rejected_without_hanging(emulator):
    raw = Raw(emulator)
    try:
        assert raw("{" + " " * 20000 + "}") == "ERR line too long"
        assert raw("PING").startswith("PONG")
    finally:
        raw.close()


# ------------------------------------------------------------ robustness
def test_unreachable_esp_falls_back_to_local_decisions():
    cfg = make_cfg()
    run = make_run(esp={"port": free_port(), "timeout_s": 0.3, "retries": 0, "retry_interval_s": 60.0})
    reqs = generate_requests(cfg, run)
    alg = make_algorithm("remote", run)
    res = simulate(cfg, run, reqs, alg)
    assert alg.stats()["fallbacks"] == len(reqs)
    assert res.rows == simulate(cfg, run, reqs, make_algorithm("eta")).rows


def test_unreachable_esp_without_fallback_raises():
    run = make_run(esp={"port": free_port(), "timeout_s": 0.3, "retries": 0, "fallback": False})
    with pytest.raises(ConnectionError):
        simulate(make_cfg(), run, generate_requests(make_cfg(), run), make_algorithm("remote", run))


def test_lost_connection_keeps_the_esp_state(emulator):
    """The link drops mid-run but the board stays up: on reconnection the PC
    sends the same config, the ESP keeps its model, decisions stay identical."""
    cfg = make_cfg()
    run = remote_run(emulator, fallback=False)
    reqs = generate_requests(cfg, run)
    alg = make_algorithm("remote", run)
    original = alg.on_request
    calls = {"n": 0}

    def flaky(r):
        calls["n"] += 1
        if calls["n"] == len(reqs) // 2:
            alg._drop()
        return original(r)

    alg.on_request = flaky
    try:
        res = simulate(cfg, run, reqs, alg)
    finally:
        alg.close()
    assert alg.stats()["reconnects"] >= 1
    assert res.rows == simulate(cfg, run, reqs, make_algorithm("eta")).rows


def test_two_runs_in_a_row_on_the_same_esp_give_the_same_result(emulator, monkeypatch):
    """Regression (found on the real board): the ESP keeps its model when it gets
    the same configuration again (right for a reconnection), so a second run of
    the same building started with the riders and clock of the first one and
    took different decisions. Each run now starts with RESET."""
    cfg = make_cfg()
    run = remote_run(emulator, fallback=False)
    reqs = generate_requests(cfg, run, seed=1)
    local = simulate(cfg, run, reqs, make_algorithm("eta")).rows

    def run_remote():
        alg = make_algorithm("remote", run)
        try:
            return simulate(cfg, run, reqs, alg).rows
        finally:
            alg.close()

    assert run_remote() == local
    assert run_remote() == local                        # same ESP, second run: still identical

    from elevator_sim.algorithms import RemoteAlgorithm
    configure = RemoteAlgorithm.configure

    def without_reset(self, c):
        configure(self, c)
        self._fresh = False

    monkeypatch.setattr(RemoteAlgorithm, "configure", without_reset)
    assert run_remote() != local                        # the bug this test guards against


def test_esp_reboot_mid_run_is_survived(emulator_exe):
    """The board reboots mid-run and loses its memory: the PC reconnects and
    resends the config; the state reports rebuild the ESP's model (phantom
    riders for stops it cannot explain). Every passenger still arrives."""
    port = free_port()
    proc = start_emulator(emulator_exe, port)
    cfg = make_cfg()
    run = make_run(esp={"port": port, "timeout_s": 2.0, "retries": 3, "fallback": False})
    reqs = generate_requests(cfg, run)
    alg = make_algorithm("remote", run)
    original = alg.on_request
    calls = {"n": 0}

    def flaky(r):
        nonlocal proc
        calls["n"] += 1
        if calls["n"] == len(reqs) // 2:
            stop(proc)
            proc = start_emulator(emulator_exe, port)
        return original(r)

    alg.on_request = flaky
    try:
        res = simulate(cfg, run, reqs, alg)
    finally:
        alg.close()
        stop(proc)
    assert alg.stats()["reconnects"] >= 1 and alg.stats()["fallbacks"] == 0
    assert res.metrics.delivered == len(reqs)


class FakeEsp:
    """TCP server answering OK to everything and a fixed reply to requests."""

    def __init__(self, reply: str):
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(1)
        self.port = self.srv.getsockname()[1]
        self.reply = reply
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        try:
            while True:
                conn, _ = self.srv.accept()
                with conn:
                    for line in conn.makefile("rb"):
                        msg = line.decode().strip()
                        if msg.startswith("{") and '"src"' in msg:
                            rid = json.loads(msg)["request_id"]
                            conn.sendall(self.reply.replace("RID", rid).encode() + b"\n")
                        else:
                            conn.sendall(b"OK\n")
        except OSError:
            pass

    def close(self):
        self.srv.close()


@pytest.mark.parametrize("reply", [
    '{"request_id":"RID","elevator_id":"Z"}',            # unknown car
    '{"request_id":"other","elevator_id":"A"}',          # wrong request
    '{"request_id":"RID","elevator_id":"A","x":1}',      # extra key
    '{"request_id":"RID"}',                              # missing key
    "ERR boom", "garbage", "",
])
def test_bad_esp_replies_are_detected(reply):
    fake = FakeEsp(reply)
    try:
        cfg = make_cfg()
        run = make_run(esp={"port": fake.port, "timeout_s": 1.0, "retries": 0, "fallback": False})
        with pytest.raises((ProtocolError, ConnectionError)):
            simulate(cfg, run, generate_requests(cfg, run)[:3], make_algorithm("remote", run))
        run = make_run(esp={"port": fake.port, "timeout_s": 1.0, "retries": 0, "retry_interval_s": 0.0})
        alg = make_algorithm("remote", run)
        reqs = generate_requests(cfg, run)[:5]
        res = simulate(cfg, run, reqs, alg)
        assert alg.stats()["fallbacks"] == 5 and res.metrics.delivered == 5
    finally:
        fake.close()


def test_answer_for_a_car_that_does_not_serve_the_floors_is_refused():
    fake = FakeEsp('{"request_id":"RID","elevator_id":"LOW"}')
    try:
        cfg = make_cfg([elevator("LOW", [0, 1, 2]), elevator("ALL")])
        run = make_run(esp={"port": fake.port, "timeout_s": 1.0, "retries": 0, "fallback": False})
        from elevator_sim.contract import Request
        with pytest.raises(ProtocolError, match="invalid answer"):
            simulate(cfg, run, [Request("R1", 0.0, 0, 9)], make_algorithm("remote", run))
    finally:
        fake.close()


def test_over_limit_calls_are_decided_locally(emulator, monkeypatch):
    monkeypatch.setattr(protocol, "MAX_RIDERS", 3)
    cfg = make_cfg()
    run = remote_run(emulator)
    reqs = generate_requests(cfg, run)
    alg = make_algorithm("remote", run)
    try:
        res = simulate(cfg, run, reqs, alg)
    finally:
        alg.close()
    assert alg.stats()["over_limit"] > 0 and alg.stats()["fallbacks"] == 0
    assert res.metrics.delivered == len(reqs)
