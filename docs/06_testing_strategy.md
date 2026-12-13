# 6. Testing strategy

Run everything with `python -m pytest`. There are 109 tests and they take about 8 s. GitHub Actions runs them on Linux and Windows, with Python 3.10 and 3.13, for every push (`.github/workflows/tests.yml`).

The tests form a pyramid: many fast unit tests at the bottom, then system
tests, and software-in-the-loop tests against the ESP32 emulator at the top.
No test uses real hardware.

| Level | What is checked | File |
|---|---|---|
| **Configuration** | The default JSON loads; 25 kinds of invalid config (typos, wrong types, out-of-range values, bad JSON, missing file) raise `ConfigError` | `test_config.py` |
| **Unit: elevator rules** | Exact tick timing of a trip, pickup-then-deliver, capacity, passing floors without stopping, SCAN order, direction tie-break, continuous position, independent clones | `test_elevator.py` |
| **Unit: predictor** | *Exactness*: freeze random mid-simulation states, stop sending calls, and check that every predicted drop-off time equals the simulated one | `test_predictor_allocators.py` |
| **Unit: allocators** | Marginal cost of an idle car = own journey; the car already on the floor is chosen; same-destination grouping; a full car is avoided; baselines behave as specified; the ablation `eta_own` differs from `eta` where expected | `test_predictor_allocators.py`, `test_simulator.py` |
| **Generator** | Reproducible with a seed; valid floors; sorted; rate within ±3σ; up/down-peak mix | `test_generator_io.py` |
| **I/O** | Request CSV round trip; output has one CALL per request, one STOP per stop, the same first columns as the input, and chronological order | `test_generator_io.py` |
| **System invariants** (every allocator) | Everybody delivered; each passenger boards and alights exactly once, at the right floors, in the allocated car; `call ≤ board < alight`; load ≤ capacity in every frame; positions inside the building; metrics consistent | `test_simulator.py` |
| **Edge cases and regressions** | Empty list; src == dst; **negative time** (it used to drop every request silently); duplicate ids; non-chronological ids; many simultaneous calls; `undelivered` counted; allocator answering a non-existent car; determinism | `test_simulator.py` |
| **Performance regression** | ETA has the lowest average journey of all 5 allocators, on 3 seeds | `test_simulator.py` |
| **CLI** | `generate`, `simulate`, `compare` end to end; bad or missing config, a requests CSV with a missing column or a non-integer value, and unreachable ESP give `error: …` and exit code 2, with no traceback | `test_cli.py` |
| **Software-in-the-loop** (ESP32 emulator, no hardware) | Builds the emulator from the *firmware's* C++ sources and runs whole simulations through TCP. It checks **identical decisions** to Python (3 seeds, plus non-chronological ids with full cars, which once diverged). 16 malformed or hostile messages each get `ERR` while the server stays responsive. An over-long line is rejected. The board is killed and restarted mid-run, and the run completes with identical results. An unreachable ESP and bad replies (wrong car, wrong request id, `ERR`, non-integer fields, garbage) are detected and either fall back or raise. In an overloaded building (more than 512 people), oversized snapshots are not sent: they are decided locally and counted as `over_limit` | `test_esp_emulator.py` |

Each regression test was checked to **fail on the old code** before the fix.
For example, re-introducing the id-sorted protocol makes three tests fail.

## Not automated, checked by hand

* The GUI: run `python -m elevator_sim gui` and check the animation against the
  CSV (a screenshot is in `docs/img/gui.png`).
* The real ESP32-S3 (hardware in the loop, by hand because CI has no board):
  `pio run -e esp32-s3 -t upload`, then `python -m elevator_sim ping --serial COM5`,
  `simulate --allocator remote --serial COM5` (519 calls, output identical to
  local `eta`, 0 fallbacks) and `scripts/esp_benchmark.py --serial COM5`
  (six message sizes, each answer checked against Python, timings in
  [esp32_measurements.md](esp32_measurements.md)). Also checked on the board:
  `ERR` on invalid values, `ERR line too long` on a 17 KB line followed by a
  correct `PONG`.
  **Bug found only on hardware:** the USB serial receive buffer was 256 bytes,
  so messages over ~300 bytes arrived corrupted (`ERR bad passenger`). The
  board's validation rejected them instead of deciding on wrong data; the
  firmware now sizes the buffer for a full message. The serial link has no flow
  control: a burst of tens of KB sent back to back can still lose bytes, which
  the PC sees as a bad reply or a timeout and retries.
  WiFi on the real board needs the user's network credentials and is the
  remaining manual step. The Wokwi files cover the classic ESP32 build.
* `tests/test_transport.py` checks the serial transport (log lines skipped,
  split reads, timeouts) on pyserial's `loop://` virtual port, without a board.
