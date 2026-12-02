"""Hardware-in-the-loop test with the ESP32 emulator (same C++ code as the firmware).

Builds the emulator with g++, starts it on a free port, runs the simulation with
the RemoteAllocator and checks that every decision is identical to the Python
EtaInsertionAllocator. Skipped if g++ is not installed.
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
from elevator_sim.protocol import ProtocolError, decode_assign, encode_alloc
from elevator_sim.model import Elevator, Passenger, Request
from elevator_sim.simulator import simulate
from tests.conftest import make_cfg

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "esp32" / "firmware" / "lib" / "allocator"


@pytest.fixture(scope="module")
def emulator(tmp_path_factory):
    if shutil.which("g++") is None:
        pytest.skip("g++ not installed")
    exe = tmp_path_factory.mktemp("emu") / ("esp_emulator" + (".exe" if sys.platform == "win32" else ""))
    cmd = ["g++", "-std=c++17", "-O2", f"-I{LIB}", str(ROOT / "esp32" / "emulator" / "esp_emulator.cpp"),
           str(LIB / "allocator.cpp"), "-o", str(exe)]
    cmd += ["-static", "-lws2_32"] if sys.platform == "win32" else ["-lpthread"]
    subprocess.run(cmd, check=True)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen([str(exe), "--port", str(port), "--quiet"], stdout=subprocess.DEVNULL)
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.05)
    yield port
    proc.kill()
    proc.wait()


def test_protocol_encoding():
    e = Elevator(1, 3, 4, 2, 8)
    e.assign(Passenger(5, 0, 3, 7))
    e.onboard.append(Passenger(2, 0, 0, 9))
    line = encode_alloc(Request(9, 10, 4, 0), [e], 2, 8, 100)
    # passengers are sorted by id: 2 (onboard) before 5 (waiting)
    assert line == "ALLOC 9 4 0 2 8 100 1 1 3 0 0 0 4 2 2 0 9 1 5 3 7 0"
    assert decode_assign("ASSIGN 9 1 42 17") == (9, 1, 42)
    with pytest.raises(ProtocolError):
        decode_assign("ERR bad header")
    with pytest.raises(ProtocolError):
        decode_assign("hello")


def test_ping_and_errors(emulator):
    cfg = make_cfg(esp={"port": emulator})
    remote = make_allocator("remote", cfg)
    try:
        assert remote.ping().startswith("PONG esp32-elevator-allocator")
        assert remote.call("ALLOC 1 2").startswith("ERR")
        assert remote.call("FOO").startswith("ERR")
    finally:
        remote.close()


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_esp_decisions_identical_to_python(emulator, seed):
    cfg = make_cfg(esp={"port": emulator}, elevators={"count": 3, "capacity": 3})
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
    assert remote_alloc.round_trips == len(reqs)
