"""Software-in-the-loop tests with the ESP32 emulator.

The emulator is built with g++ from the *firmware's* allocator sources and runs
behind the same TCP protocol as the board. No real hardware is involved: this
checks the C++ port and the PC <-> ESP link, not the ESP32 itself.
Skipped if g++ is not installed.
"""
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from elevator_sim.allocators import RemoteAllocator, make_allocator
from elevator_sim.generator import generate_requests
from elevator_sim.model import Elevator, Passenger, Request
from elevator_sim.protocol import (MAX_PASSENGERS, ProtocolError, SnapshotTooLarge, check_limits,
                                   decode_assign, encode_alloc)
from elevator_sim.simulator import simulate
from tests.conftest import make_cfg

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "esp32" / "firmware" / "lib" / "allocator"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def emulator_exe(tmp_path_factory):
    if shutil.which("g++") is None:
        pytest.skip("g++ not installed")
    exe = tmp_path_factory.mktemp("emu") / ("esp_emulator" + (".exe" if sys.platform == "win32" else ""))
    cmd = ["g++", "-std=c++17", "-O2", "-Wall", "-Wextra", f"-I{LIB}",
           str(ROOT / "esp32" / "emulator" / "esp_emulator.cpp"), str(LIB / "allocator.cpp"), "-o", str(exe)]
    cmd += ["-static", "-lws2_32"] if sys.platform == "win32" else ["-lpthread"]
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
    pytest.fail(f"emulator did not accept connections on port {port} within 10 s")


def stop(proc):
    proc.kill()
    proc.wait()


@pytest.fixture(scope="module")
def emulator(emulator_exe):
    port = free_port()
    proc = start_emulator(emulator_exe, port)
    yield port
    stop(proc)


def raw_exchange(port, payload: bytes) -> str:
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(payload)
        buf = b""
        while not buf.endswith(b"\n"):
            chunk = s.recv(4096)
            if not chunk:
                break
            buf += chunk
    return buf.decode().strip()


# ------------------------------------------------------------------ protocol
def test_protocol_encoding_keeps_fifo_order():
    e = Elevator(1, 3, 4, 2, 8)
    e.assign(Passenger(5, 0, 3, 7))
    e.assign(Passenger(1, 0, 3, 8))        # later call with a smaller id: must stay 2nd
    e.onboard.append(Passenger(2, 0, 0, 9))
    line = encode_alloc(Request(9, 10, 4, 0), [e], 2, 8, 1000)
    assert line == "ALLOC 9 4 0 2 8 1000 1 1 3 0 0 0 4 3 2 0 9 1 5 3 7 0 1 3 8 0"
    assert decode_assign("ASSIGN 9 1 42 17") == (9, 1, 42)
    with pytest.raises(ProtocolError):
        decode_assign("ERR bad header")
    with pytest.raises(ProtocolError):
        decode_assign("hello")


# ------------------------------------------------------- C++ == Python decisions
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_esp_decisions_identical_to_python(emulator, seed):
    cfg = make_cfg(esp={"port": emulator, "fallback": False}, elevators={"count": 3, "capacity": 3})
    reqs = generate_requests(cfg, seed=seed)
    local = simulate(cfg, reqs, make_allocator("eta", cfg), record_frames=False)
    remote_alloc = make_allocator("remote", cfg)
    assert isinstance(remote_alloc, RemoteAllocator)
    try:
        remote = simulate(cfg, reqs, remote_alloc, record_frames=False)
    finally:
        remote_alloc.close()
    assert [p.elevator for p in local.passengers] == [p.elevator for p in remote.passengers]
    assert local.metrics.total_journey == remote.metrics.total_journey
    assert remote_alloc.stats()["round_trips"] == len(reqs)


def test_identical_when_ids_are_not_chronological(emulator):
    """Regression (review bug 2): ids in reverse call order + full cars used to make
    the C++ board passengers in a different order than Python."""
    cfg = make_cfg(esp={"port": emulator, "fallback": False},
                   elevators={"count": 2, "capacity": 2, "initial_floors": [9, 9]})
    # the cars start at the top: lobby calls (one per second, ids DEcreasing) pile up
    # before a car arrives, so the boarding order at the lobby decides who rides first
    dsts = [9, 2, 7, 4, 8, 3, 6, 5]
    reqs = [Request(1000 - i, i, 0, dsts[i % 8]) for i in range(16)]
    local = simulate(cfg, reqs, make_allocator("eta", cfg), record_frames=False)
    remote_alloc = make_allocator("remote", cfg)
    try:
        remote = simulate(cfg, reqs, remote_alloc, record_frames=False)
    finally:
        remote_alloc.close()
    assert [p.elevator for p in local.passengers] == [p.elevator for p in remote.passengers]
    assert local.metrics.total_journey == remote.metrics.total_journey


def test_same_cost_for_a_full_car_with_unordered_ids(emulator):
    """Two people wait at the same floor for a 1-seat car; the one who called
    first (larger id) must board first on both sides."""
    from elevator_sim.allocators import EtaInsertionAllocator
    e = Elevator(0, 0, 1, 2, 8)
    e.assign(Passenger(9, 0, 0, 9))   # called first, goes far
    e.assign(Passenger(3, 1, 0, 1))   # called later, smaller id, goes near
    req = Request(10, 0, 2, 5)        # id 10, at t=0, from floor 2 to floor 5
    py_cost = EtaInsertionAllocator(2, 8, 10).marginal_cost(e, req)
    reply = raw_exchange(emulator, (encode_alloc(req, [e], 2, 8, 100000) + "\n").encode())
    assert decode_assign(reply) == (10, 0, py_cost)


# ------------------------------------------------------------- C++ validation
@pytest.mark.parametrize("line", [
    "ALLOC",                                                   # (blank lines are ignored: keep-alive)
    "FOO",
    "ALLOC 1 2",
    "ALLOC 1 0 5 0 8 1000 1 0 0 0 0 0 4 0",                    # floor_travel_time = 0
    "ALLOC 1 0 5 2 8 1000000000000000 1 0 0 0 0 0 4 0",        # absurd max_ticks
    "ALLOC 1 0 5 2 8 1000 0",                                  # no car
    "ALLOC 1 0 5 2 8 1000 17" + " 0 0 0 0 0 4 0" * 17,         # too many cars
    "ALLOC 1 3 3 2 8 1000 1 0 0 0 0 0 4 0",                    # src == dst
    "ALLOC 1 0 5 2 8 1000 1 0 0 7 0 0 4 0",                    # dir = 7
    "ALLOC 1 0 5 2 8 1000 1 0 0 0 5 0 4 0",                    # moving_left > F
    "ALLOC 1 0 5 2 8 1000 1 0 0 0 1 0 4 0",                    # moving without direction
    "ALLOC 1 0 5 2 8 1000 1 0 0 0 0 0 0 0",                    # capacity 0
    "ALLOC 1 0 5 2 8 1000 1 0 0 0 0 0 4 600",                  # 600 passengers announced
    "ALLOC 1 0 5 2 8 1000 1 0 0 0 0 0 1 2 1 0 3 1 2 0 4 1",    # 2 on board, capacity 1
    "ALLOC 1 0 5 2 8 1000 2 0 0 0 0 0 4 0 0 1 0 0 0 4 0",      # duplicate car id
    "ALLOC 1 0 5 2 8 1000 1 0 0 0 0 0 4 0 999",                # trailing data
])
def test_malformed_messages_get_err_and_server_survives(emulator, line):
    assert raw_exchange(emulator, (line + "\n").encode()).startswith("ERR")
    assert raw_exchange(emulator, b"PING\n").startswith("PONG")


def test_over_long_line_is_rejected_without_hanging(emulator):
    reply = raw_exchange(emulator, b"ALLOC " + b"1 " * 20000 + b"\n")
    assert reply == "ERR line too long"
    assert raw_exchange(emulator, b"PING\n").startswith("PONG")


# ------------------------------------------------------ link robustness (bug 4)
def test_unreachable_esp_falls_back_to_local_decisions(cfg):
    cfg = make_cfg(esp={"port": free_port(), "timeout_s": 0.3, "retries": 0, "retry_interval_s": 60.0})
    reqs = generate_requests(cfg)
    alloc = make_allocator("remote", cfg)
    res = simulate(cfg, reqs, alloc, record_frames=False)
    local = simulate(cfg, reqs, make_allocator("eta", cfg), record_frames=False)
    assert alloc.stats()["fallbacks"] == len(reqs)
    assert res.metrics.total_journey == local.metrics.total_journey


def test_unreachable_esp_without_fallback_raises():
    cfg = make_cfg(esp={"port": free_port(), "timeout_s": 0.3, "retries": 0, "fallback": False})
    alloc = make_allocator("remote", cfg)
    with pytest.raises(ConnectionError):
        simulate(cfg, generate_requests(cfg), alloc, record_frames=False)


def test_esp_reboot_mid_run_is_survived(emulator_exe):
    """Kill the board in the middle of a run, restart it: the simulation completes,
    reconnects, and all decisions still equal the local ones (stateless protocol)."""
    port = free_port()
    proc = start_emulator(emulator_exe, port)
    cfg = make_cfg(esp={"port": port, "timeout_s": 1.0, "retries": 3, "retry_interval_s": 0.0})
    reqs = generate_requests(cfg)
    alloc = make_allocator("remote", cfg)
    calls = {"n": 0}
    original = alloc._remote_decision

    def flaky(request, elevators):
        nonlocal proc
        calls["n"] += 1
        if calls["n"] == len(reqs) // 2:
            stop(proc)                       # board reboots...
            proc = start_emulator(emulator_exe, port)   # ...and comes back
        return original(request, elevators)

    alloc._remote_decision = flaky
    try:
        res = simulate(cfg, reqs, alloc, record_frames=False)
    finally:
        alloc.close()
        stop(proc)
    local = simulate(cfg, reqs, make_allocator("eta", cfg), record_frames=False)
    assert alloc.stats()["reconnects"] >= 1
    assert alloc.stats()["fallbacks"] == 0
    assert res.metrics.total_journey == local.metrics.total_journey


class _FakeEsp:
    """Tiny TCP server answering every line with a fixed reply."""

    def __init__(self, reply: str):
        import threading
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
                    f = conn.makefile("rb")
                    for line in f:
                        rid = line.split()[1].decode() if line.startswith(b"ALLOC") else "0"
                        conn.sendall(self.reply.format(rid=rid).encode() + b"\n")
        except OSError:
            pass

    def close(self):
        self.srv.close()


@pytest.mark.parametrize("reply", ["ASSIGN {rid} 99 0 1", "ASSIGN 123456 0 0 1", "ERR boom", "garbage",
                                   "ASSIGN x 0 0", "ASSIGN {rid} 0.5 0", "ASSIGN", "éé"])
def test_bad_esp_replies_are_detected(reply):
    fake = _FakeEsp(reply)
    try:
        cfg = make_cfg(esp={"port": fake.port, "fallback": False})
        alloc = make_allocator("remote", cfg)
        with pytest.raises(ProtocolError):
            simulate(cfg, [Request(0, 0, 0, 5)], alloc, record_frames=False)
        alloc.close()
        cfg = make_cfg(esp={"port": fake.port, "fallback": True})
        alloc = make_allocator("remote", cfg)
        res = simulate(cfg, [Request(0, 0, 0, 5)], alloc, record_frames=False)
        assert res.metrics.delivered == 1 and alloc.stats()["fallbacks"] == 1
        alloc.close()
    finally:
        fake.close()


# ------------------------------------------- traffic beyond the ESP message size
OVERLOAD = dict(building={"floors": 3}, elevators={"count": 2, "capacity": 200})


def overload_requests(n=560):
    """A burst far beyond what 2 cars can absorb at once: the number of people
    in the system climbs above MAX_PASSENGERS (kept small: 3 floors, big cars)."""
    return [Request(i, i // 140, 0, 1 + i % 2) for i in range(n)]


def test_check_limits():
    cars = [Elevator(0, 0, 4, 2, 8)]
    for i in range(MAX_PASSENGERS):
        cars[0].waiting.append(Passenger(i, 0, 0, 3))
    check_limits(cars, "ALLOC")
    cars[0].waiting.append(Passenger(999, 0, 0, 3))
    with pytest.raises(SnapshotTooLarge):
        check_limits(cars, "ALLOC")
    with pytest.raises(SnapshotTooLarge):
        check_limits([], "x" * 20000)


def test_oversized_snapshots_are_decided_locally_and_counted_apart(emulator):
    """Review 2, point 1: an overloaded building used to send messages the ESP
    rejects (ERR too many passengers), mixed up with link failures."""
    cfg = make_cfg(esp={"port": emulator}, **OVERLOAD)
    reqs = overload_requests()
    alloc = make_allocator("remote", cfg)
    try:
        res = simulate(cfg, reqs, alloc, record_frames=False)
    finally:
        alloc.close()
    stats = alloc.stats()
    assert stats["over_limit"] > 0 and stats["fallbacks"] == 0
    assert stats["round_trips"] + stats["over_limit"] == len(reqs)
    local = simulate(cfg, reqs, make_allocator("eta", cfg), record_frames=False)
    assert res.metrics.total_journey == local.metrics.total_journey


def test_oversized_snapshot_without_fallback_raises(emulator):
    cfg = make_cfg(esp={"port": emulator, "fallback": False}, **OVERLOAD)
    alloc = make_allocator("remote", cfg)
    try:
        with pytest.raises(SnapshotTooLarge):
            simulate(cfg, overload_requests(), alloc, record_frames=False)
    finally:
        alloc.close()
