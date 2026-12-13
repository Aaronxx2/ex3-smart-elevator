"""Serial transport, tested on pyserial's virtual loopback port (no board needed):
whatever is written comes back, so we can play the board's side ourselves."""
import pytest

from elevator_sim.transport import SerialTransport

serial = pytest.importorskip("serial")


@pytest.fixture
def loop():
    link = SerialTransport("loop://", 115200, timeout_s=0.3)
    link.open()
    yield link
    link.close()


def test_logs_are_skipped_and_kept(loop):
    loop.ser.write(b"# WiFi: joining...\r\n# booted\nPONG esp32\n")
    assert loop.readline() == "PONG esp32"
    assert list(loop.logs) == ["# WiFi: joining...", "# booted"]


def test_lines_split_across_reads(loop):
    loop.ser.write(b"ASSIGN 1 ")
    loop.ser.write(b"2 3 4\nASSIGN 5 6 7 8\n")
    assert loop.readline() == "ASSIGN 1 2 3 4"
    assert loop.readline() == "ASSIGN 5 6 7 8"


def test_timeout_is_an_oserror(loop):
    with pytest.raises(TimeoutError):
        loop.readline()
    assert issubclass(TimeoutError, OSError)   # what RemoteAllocator retries on


def test_open_flushes_stale_input():
    link = SerialTransport("loop://", 115200, timeout_s=0.3)
    link.open()
    # on loop:// the newline sent at open comes straight back: it must be gone
    assert link.ser.in_waiting == 0
    link.send("PING")                       # echoed by the loopback
    assert link.readline() == "PING"
    link.close()
    assert not link.is_open
