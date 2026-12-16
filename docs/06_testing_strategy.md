# 6. Testing strategy

`python -m pytest` runs 140 tests in about 15 s. GitHub Actions runs:

* the tests on Linux and Windows, with Python 3.10 and 3.13. The C++ emulator
  is built on both systems, and `REQUIRE_EMULATOR=1` makes the ESP tests fail
  instead of being skipped if no compiler is found;
* the command line once, on our building and on the contract example;
* a `firmware` job that compiles the real ESP32 firmware with PlatformIO, for
  the ESP32-S3 and for the classic ESP32.

| level | file | what it checks |
|---|---|---|
| Contract | `test_contract.py` | our config files AND the messages / output rows we produce validate against the official JSON schema (`jsonschema`, draft 2020-12); strict parsing (18 invalid configs: extra keys at every level, missing keys, booleans or strings as numbers, bounds...); each of the 8 rules of section 13; message round trips; run-config strictness |
| Car model | `test_car.py` | travel time vs the closed forms (triangular and trapezoidal profiles); profile from a moving start; continuous, monotonic position; exact timeline of a trip (doors, boarding, motion); late rider joining open doors; re-targeting only if the car can brake; a full car rejects only riders going its way (riders going the other way wait for the return pass); a full car does not stop to pick up; **a car going up passes a rider going down and takes them on the way back**; riders of one floor going opposite ways board on separate passes; turn-round at the farthest call; **`queue()` equals the doors the car really opens** (40 random cases) |
| Algorithms | `test_algorithms.py` | only eligible cars are chosen (5 algorithms); round robin; eta prefers the car already there; **eta counts the delay imposed on others where eta_own does not**; prediction = simulation when boarding is deterministic; **with `std = 0` the twin never needs a correction** (the twin and the simulator follow the same rules); resync rebuilds riders and phantoms; **resync keeps a moving twin moving** (same speed, from the reported floor) and lets doors on the reported floor finish; the oracle reads the real cars without changing them; contract errors |
| Simulator | `test_simulator.py` | for each algorithm: 3 rows per request (ASSIGN ≤ PICKUP < DROPOFF, right floors, car serving both floors), chronological file; metrics recomputed from the output file equal the simulator's; reproducibility; boarding times fixed by the seed; full car → new call `R2-r2` and journey counted from the first call; invalid request lists; a contract-breaking algorithm is refused (rule 8); drain limit; GUI frames; ranking on the main scenario |
| Files, CLI | `test_generator_io_cli.py` | generator reproducible, sorted, valid, only served trips; exact CSV headers and formats; bad CSV files; every CLI command; exit code 2 with a clear message; **a mistyped `--requests` path is an error** (no new file is generated) |
| Serial link | `test_transport.py` | log lines skipped, split reads, timeouts; **`SYNC` drops replies left over from an earlier session**; opening fails cleanly if the board never answers (on pyserial's `loop://`, no board) |
| ESP32 port (software in the loop) | `test_esp_emulator.py` | builds the emulator from the firmware sources with `-Werror`; **output identical to Python, row for row**, on 3 buildings (ours, the contract example, random boarding + skipped floors + a 2-person car with re-requests); protocol conversation; 11 malformed messages get `ERR` and the state survives; invalid configs; over-long line; unreachable ESP (fallback / error); lost link keeps the ESP state (identical output); ESP reboot mid-run (everyone delivered); **two runs in a row on the same ESP give the same result** (and, without `RESET`, they do not: the test checks both); 8 bad replies detected; an answer for a car that does not serve the floors; over-limit calls decided locally |

The tests were checked to catch deliberate bugs: removing the braking check
from `Car._retarget` fails the re-targeting test, and removing the phantom
riders from the Python `resync` fails 5 tests (the resync test, and the C++
parity on all 3 buildings, since the C++ side still creates them).

## Hardware in the loop (by hand: CI has no board)

On the ESP32-S3, firmware 2.1:

```powershell
cd esp32/firmware; pio run -e esp32-s3 -t upload; cd ../..
python -m elevator_sim simulate --algorithm remote --serial COM5 --out output/esp32_s3/output_remote.csv
python -m elevator_sim simulate --algorithm remote --host 192.168.1.121 --out output/esp32_s3_wifi/output_remote.csv
python scripts/esp_benchmark.py --serial COM5
```

* Main scenario, 520 calls: 2 runs over USB and 2 over WiFi (home 2.4 GHz
  network, very weak signal, −84 to −95 dBm). All 4 output files are
  **identical** to the local `eta` run, with 0 fallbacks.
* `esp_benchmark.py`: 5 load cases. Every answer is checked against Python;
  the timings are in [esp32_measurements.md](esp32_measurements.md).

Bugs found on the board, which the emulator alone did not show (each now has a
test):

* **State kept between runs.** The ESP keeps its model when it receives the
  same configuration again. That is right for a reconnection, but a second run
  of the same building then started with the riders and clock of the previous
  one. Its decisions differed from the second call on, with no error shown.
  Fix: each run starts with `RESET`.
* **Late reply read as the wrong answer.** A `PONG` that arrived after its
  timeout was read by the next session as the answer to the configuration.
  Fix: when the serial port opens, the PC sends `SYNC <random token>` and
  drops everything until the same line comes back.
* **Out of memory.** With 1000 riders the board ran out of memory and rebooted
  (`abort()`), because each C++ rider carried its id string and every
  prediction copies the car. Fix: riders without the id (`eta` never reads
  it). An out-of-memory error now answers `ERR out of memory` instead of
  crashing, and the PC's shadow then decides.
* **Resets on the serial port.** Closing the USB serial port resets the
  ESP32-S3. The `WIFI` command reports uptime and reset reason to tell such
  resets apart.
* **WiFi latency.** WiFi power save added about 100 ms per call. The firmware
  turns it off (`WiFi.setSleep(false)`).

During one WiFi run the board lost the network after 39 calls. The PC decided
the remaining calls with its shadow copy of the algorithm, so every passenger
was still served. That is the fallback working as designed. The same protocol
and code also run over TCP on the emulator in every test.

## Checked by hand

* The GUI (`python -m elevator_sim gui`): animation against the output CSV;
  screenshot in `docs/img/gui.png`.
* Files from other students' tools can be checked with
  `python -m elevator_sim validate --config ... --requests ... --output ...`.
