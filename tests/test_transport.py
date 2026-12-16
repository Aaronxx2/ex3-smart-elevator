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
    loop.ser.write(b"# WiFi: joining...\r\n# booted\nE (454888) wifi:sta is connecting\nPONG esp32\n")
    assert loop.readline() == "PONG esp32"
    assert list(loop.logs) == ["# WiFi: joining...", "# booted", "E (454888) wifi:sta is connecting"]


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


def test_sync_drops_replies_left_over_from_an_earlier_session():
    """Regression (real board): a late PONG from an earlier session was read as
    the answer to the configuration. On open, SYNC <token> realigns the link."""
    t = SerialTransport("loop://", 115200, 0.5)
    t.open()
    t.ser.write(b"PONG late\nOK\n")          # replies nobody is waiting for any more
    t._sync()
    t.send("next")
    assert t.readline() == "next"


def test_open_fails_if_the_board_never_answers_sync(monkeypatch):
    monkeypatch.setattr(SerialTransport, "SYNC_WAIT_S", 0.3)
    t = SerialTransport("loop://", 115200, 0.1)
    monkeypatch.setattr(SerialTransport, "send", lambda self, line: None)   # silent board
    with pytest.raises(TimeoutError):
        t.open()
    assert not t.is_open
