# 6. Testing strategy

`python -m pytest` runs 130 tests in about 15 s. GitHub Actions runs them on
Linux and Windows with Python 3.10 and 3.13, builds the emulator, and runs the
command line once.

| level | file | what it checks |
|---|---|---|
| Contract | `test_contract.py` | our config files AND the messages / output rows we produce validate against the official JSON schema (`jsonschema`, draft 2020-12); strict parsing (18 invalid configs: extra keys at every level, missing keys, booleans or strings as numbers, bounds...); each of the 8 rules of section 13; message round trips; run-config strictness |
| Car model | `test_car.py` | travel time vs the closed forms (triangular and trapezoidal profiles); profile from a moving start; continuous, monotonic position; exact timeline of a trip (doors, boarding, motion); late rider joining open doors; re-targeting only if the car can brake; full car rejects (and waits in prediction mode); a full car does not stop to pick up; SCAN order and direction keeping |
| Algorithms | `test_algorithms.py` | only eligible cars are chosen (5 algorithms); round robin; eta prefers the car already there; **eta counts the delay imposed on others where eta_own does not**; prediction = simulation when boarding is deterministic; **with `std = 0` the twin never needs a correction** (the twin and the simulator follow the same rules); resync rebuilds riders and phantoms; contract errors |
| Simulator | `test_simulator.py` | for each algorithm: 3 rows per request (ASSIGN ≤ PICKUP < DROPOFF, right floors, car serving both floors), chronological file; metrics recomputed from the output file equal the simulator's; reproducibility; boarding times fixed by the seed; full car → new call `R2-r2` and journey counted from the first call; invalid request lists; a contract-breaking algorithm is refused (rule 8); drain limit; GUI frames; ranking on the main scenario |
| Files, CLI | `test_generator_io_cli.py` | generator reproducible, sorted, valid, only served trips; exact CSV headers and formats; bad CSV files; every CLI command; exit code 2 with a clear message |
| Serial link | `test_transport.py` | log lines skipped, split reads, timeouts (on pyserial's `loop://`, no board) |
| ESP32 port (software in the loop) | `test_esp_emulator.py` | builds the emulator from the firmware sources with `-Werror`; **output identical to Python, row for row**, on 3 buildings (ours, the contract example, random boarding + skipped floors + a 2-person car with re-requests); protocol conversation; 11 malformed messages get `ERR` and the state survives; invalid configs; over-long line; unreachable ESP (fallback / error); lost link keeps the ESP state (identical output); ESP reboot mid-run (everyone delivered); 8 bad replies detected; an answer for a car that does not serve the floors; over-limit calls decided locally |

The tests were checked to catch deliberate bugs: removing the braking check
from `Car._retarget` fails the re-targeting test, and removing the phantom
riders from the Python `resync` fails 5 tests (the resync test, and the C++
parity on all 3 buildings, since the C++ side still creates them).

## Hardware in the loop (by hand: CI has no board)

On the ESP32-S3 (USB cable, COM5):

```powershell
cd esp32/firmware; pio run -e esp32-s3 -t upload; cd ../..
python -m elevator_sim ping --serial COM5
python -m elevator_sim simulate --algorithm remote --serial COM5 --out output/esp32_s3/output_remote.csv
python scripts/esp_benchmark.py --serial COM5
```

* all 520 calls of the main scenario decided by the board: the output file is
  **identical** to the local `eta` run (`output/esp32_s3/`), 0 fallbacks;
* `esp_benchmark.py`: 5 load cases, every answer checked against Python,
  timings in [esp32_measurements.md](esp32_measurements.md).
* Found on the board: closing the USB serial port resets the ESP32-S3; the
  `WIFI` command now reports uptime and reset reason to tell such resets apart.
* Bug found this way (the emulator could not show it): with 1000 riders the
  board ran out of memory and rebooted (`abort()`), because each C++ rider
  carried its id string and every prediction copies the car. Fix: riders
  without the id (eta never reads it), and an out-of-memory error now answers
  `ERR out of memory` instead of crashing (the PC's shadow then decides).

Over WiFi (home 2.4 GHz network, very weak signal: −84 to −95 dBm):

```powershell
python -m elevator_sim simulate --algorithm remote --host 192.168.1.121 --out output/esp32_s3_wifi/output_remote.csv
```

* 4 runs of the 520 calls. 3 runs: all decided by the board, output
  **identical** to Python (`output/esp32_s3_wifi/`), 0 fallbacks. 1 run: the
  board lost the network after 39 calls; the PC decided the other 481 with its
  shadow and the output was still identical (the fallback works as designed).
* WiFi power save added ~100 ms per call (114 ms per call vs ~40 ms without);
  the firmware now turns it off (`WiFi.setSleep(false)`).

The same protocol and code also run over TCP on the emulator in every test.

## Checked by hand

* The GUI (`python -m elevator_sim gui`): animation against the output CSV;
  screenshot in `docs/img/gui.png`.
* Files from other students' tools can be checked with
  `python -m elevator_sim validate --config ... --requests ... --output ...`.
