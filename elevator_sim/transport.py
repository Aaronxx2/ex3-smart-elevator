"""Byte transports for the PC <-> ESP32 line protocol.

Both carry exactly the same ASCII lines (see protocol.py):
  * TcpTransport    - WiFi: TCP client to the board's port 5000 (the assignment's link);
  * SerialTransport - USB serial console of the board, for bring-up, tests and
                      measurements when the board is not on a WiFi network.
On the serial console the firmware also prints logs; they start with "# " and
are skipped (the last ones are kept in ``logs`` for diagnostics).

Every failure is raised as an OSError subclass (timeouts included), which is
what RemoteAllocator retries on.
"""
from __future__ import annotations

import socket
import random
import re
import time
from collections import deque


class TcpTransport:
    def __init__(self, host: str, port: int, timeout_s: float):
        self.host, self.port, self.timeout_s = host, port, timeout_s
        self.sock: socket.socket | None = None
        self._buf = b""

    def describe(self) -> str:
        return f"{self.host}:{self.port} (WiFi/TCP)"

    @property
    def is_open(self) -> bool:
        return self.sock is not None

    def open(self) -> None:
        self.sock = socket.create_connection((self.host, self.port), timeout=self.timeout_s)
        self.sock.settimeout(self.timeout_s)
        self._buf = b""

    def close(self) -> None:
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
        self.sock = None
        self._buf = b""

    def send(self, line: str) -> None:
        self.sock.sendall((line + "\n").encode("ascii"))

    def readline(self) -> str:
        while b"\n" not in self._buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("ESP closed the connection")
            self._buf += chunk
        line, self._buf = self._buf.split(b"\n", 1)
        return line.decode("ascii", errors="replace").strip()


# ESP-IDF driver logs printed on the same console, e.g. "E (454888) wifi:sta is connecting"
_IDF_LOG = re.compile(r"^[EWIDV] \(\d+\) ")


class SerialTransport:
    LOG_PREFIX = "#"

    def __init__(self, port: str, baudrate: int, timeout_s: float):
        self.port, self.baudrate, self.timeout_s = port, baudrate, timeout_s
        self.ser = None
        self._buf = b""
        self.logs: deque[str] = deque(maxlen=50)

    def describe(self) -> str:
        return f"{self.port} (USB serial)"

    @property
    def is_open(self) -> bool:
        return self.ser is not None

    def open(self) -> None:
        try:
            import serial  # pyserial, optional dependency
        except ImportError:
            raise ConnectionError("the serial transport needs pyserial: pip install pyserial") from None
        # serial_for_url accepts real ports ("COM5", "/dev/ttyACM0") and pyserial
        # test URLs such as "loop://" (used by the tests)
        ser = serial.serial_for_url(self.port, do_not_open=True)
        ser.baudrate = self.baudrate
        ser.timeout = 0.05
        ser.write_timeout = self.timeout_s
        # Keep DTR/RTS low: toggling them resets ESP32 boards (auto-reset circuit
        # or the USB-Serial/JTAG of the S3), which would cost a full boot.
        ser.dtr = False
        ser.rts = False
        ser.open()  # raises serial.SerialException, an OSError subclass
        # The board may hold a partial line from an earlier session (an aborted
        # write): a newline terminates it. A blank or garbage line only yields an
        # ignored keep-alive or an ERR, which the input flush below discards.
        ser.write(b"\n")
        ser.flush()
        time.sleep(0.05)
        ser.reset_input_buffer()
        self.ser = ser
        self._buf = b""
        try:
            self._sync()
        except BaseException:
            self.close()
            raise

    SYNC_WAIT_S = 6.0      # the board may be booting (closing the port resets an ESP32-S3)

    def _sync(self) -> None:
        """Align replies with requests. A reply from an earlier session can still
        arrive after the flush (found on the board: a late PONG was read as the
        answer to the configuration). Send ``SYNC <random token>`` until the
        same line comes back and drop everything received before it."""
        token = f"SYNC {random.getrandbits(48):012x}"
        deadline = time.monotonic() + max(self.SYNC_WAIT_S, self.timeout_s)
        saved = self.timeout_s
        self.timeout_s = 0.5
        try:
            while True:
                self.send(token)
                try:
                    while True:
                        if self.readline() == token:
                            return
                except TimeoutError:
                    if time.monotonic() > deadline:
                        raise TimeoutError(f"no answer to SYNC from {self.port}") from None
        finally:
            self.timeout_s = saved

    def close(self) -> None:
        if self.ser is not None:
            try:
                self.ser.close()
            except OSError:
                pass
        self.ser = None
        self._buf = b""

    def send(self, line: str) -> None:
        self.ser.write((line + "\n").encode("ascii"))
        self.ser.flush()

    def readline(self) -> str:
        deadline = time.monotonic() + self.timeout_s
        while True:
            while b"\n" in self._buf:
                raw, self._buf = self._buf.split(b"\n", 1)
                line = raw.decode("ascii", errors="replace").strip()
                if not line:
                    continue
                if line.startswith(self.LOG_PREFIX) or _IDF_LOG.match(line):
                    self.logs.append(line)
                    continue
                return line
            if time.monotonic() > deadline:
                raise TimeoutError(f"no reply from {self.port} within {self.timeout_s} s")
            chunk = self.ser.read(self.ser.in_waiting or 1)
            if chunk:
                self._buf += chunk
