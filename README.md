# Smart Elevator System: end-to-end design (Ex3)

An online **destination-dispatch** allocation system for a building with several
elevators. It includes a reproducible simulator, five allocation methods (ours, an ablation and three baselines), an
animated GUI, and an **ESP32 implementation** of the allocator that talks to the
simulator over WiFi (with a PC emulator and a Wokwi project for running it
without a board).

![GUI](docs/img/gui.png)

**Result:** over 5 scenarios × 10 seeds, the ETA marginal-cost allocator has
the lowest average call-to-arrival time everywhere. It is **12–32 % better than
a load-aware nearest-car baseline** (default scenario: 60.4 ± 2.1 s vs
76.4 ± 4.7 s), with a 21–35 % shorter 95th percentile. An ablation shows that
the "delay caused to others" term is responsible for part of the gain. The
ESP32 C++ code makes exactly the same decisions as the Python simulator
(software-in-the-loop, on a PC emulator: no board was available). See
[docs/07_results.md](docs/07_results.md), which also lists the model
simplifications.

## Assignment map

| # | Task | Where |
|---|---|---|
| 1 | Repository | this repo |
| 2 | Optimization problem | [docs/01_problem_definition.md](docs/01_problem_definition.md) |
| 3 | High-level design | [docs/02_high_level_design.md](docs/02_high_level_design.md) |
| 4 | Low-level design (classes, methods) | [docs/03_low_level_design.md](docs/03_low_level_design.md) |
| 5 | Allocation method | [docs/04_allocation_algorithm.md](docs/04_allocation_algorithm.md), `elevator_sim/allocators.py` |
| 6 | Simulation parameters (JSON) | [config/simulation.json](config/simulation.json), [docs/05_simulation_parameters.md](docs/05_simulation_parameters.md) |
| 7 | Time-based requests + auto-generator | `elevator_sim/generator.py`, [data/requests.csv](data/requests.csv) |
| 8 | Full simulation + GUI | `elevator_sim/simulator.py`, `elevator_sim/gui.py` |
| 9 | Testing strategy | [docs/06_testing_strategy.md](docs/06_testing_strategy.md), `tests/` (109 tests, CI on Linux + Windows, Python 3.10 and 3.13) |
| 10 | Output = request list + allocation + one line per stop | `output/allocation_eta.csv` (format below) |
| 11 | Allocation on ESP32 over WiFi | `esp32/firmware/`, `esp32/emulator/`, [docs/protocol.md](docs/protocol.md) |
| 12 | Conclusions | [docs/07_results.md](docs/07_results.md), [docs/experiments.md](docs/experiments.md) |

## Quick start

Requirements: Python ≥ 3.10 (tkinter is included). The simulator only needs
the standard library. `pip install -r requirements-dev.txt` adds matplotlib
(for the chart) and pytest, and `pip install -e .[plot,test]` does the same
through `pyproject.toml`.

```powershell
python -m elevator_sim generate              # config/simulation.json -> data/requests.csv
python -m elevator_sim simulate              # ETA allocator -> output/allocation_eta.csv + metrics
python -m elevator_sim compare               # all allocators + output/comparison.png
python -m elevator_sim gui                   # animated replay (space = play/pause)
python -m pytest                             # 109 tests
python scripts/run_experiments.py            # 5 scenarios x 10 seeds -> docs/experiments.md
```

Options: `--config`, `--requests`,
`--allocator {round_robin,nearest,nearest_load,eta_own,eta,remote}`, `--out`,
`--gui`, `--host`, `--port`, `--serial COMx` (USB link to the board). An error (bad config, unreachable ESP…) prints
`error: …` and exits with code 2.

## ESP32 part

The allocator is written once in portable C++ (`esp32/firmware/lib/allocator`)
and runs in three ways:

| Mode | How |
|---|---|
| **PC emulator** (no board needed) | `powershell -File esp32/emulator/build.ps1`, then `esp32/emulator/esp_emulator.exe --port 5000` |
| **Wokwi** (simulated ESP32) | VS Code + PlatformIO + the Wokwi extension: `cd esp32/firmware; pio run -e esp32dev`, then *Wokwi: Start Simulator* (`wokwi.toml` forwards localhost:5000) |
| **Real ESP32** | Copy `esp32/firmware/src/wifi_secrets.example.h` to `wifi_secrets.h` (git-ignored) and fill in your WiFi, run `pio run -e esp32-s3 -t upload` (or `-e esp32dev` for a classic ESP32), and set `esp.host` to the IP printed on the serial monitor |

Then, from the PC:

```powershell
python -m elevator_sim ping                        # PONG esp32-elevator-allocator/1.1
python -m elevator_sim simulate --allocator remote # every call is decided by the ESP32
python -m elevator_sim compare --remote            # remote results == local eta results
```

If the ESP becomes unreachable during `simulate --allocator remote`, calls are
retried on a new connection, then decided locally with the same algorithm. The
number of fallbacks is printed (`esp.fallback` in the JSON; `compare --remote`
never falls back). Calls made while more than 512 people are in the building
exceed one ESP message and are decided locally too, reported as `over_limit`.

### Real board (ESP32-S3), verified

The firmware was built with PlatformIO and run on an ESP32-S3 (QFN56, 240 MHz,
4 MB flash, native USB). The same line protocol is served over WiFi (TCP port
5000) **and** over the USB cable, so the board can be tested without a network:

```powershell
pip install platformio pyserial
cd esp32/firmware; pio run -e esp32-s3 -t upload; cd ../..
python -m elevator_sim ping --serial COM5
python -m elevator_sim simulate --allocator remote --serial COM5
python scripts/esp_benchmark.py --serial COM5      # -> docs/esp32_measurements.md
```

All 519 calls of the main scenario were decided by the board: the output CSV
is identical to the local `eta` run (`output/esp32_s3/`), 0 fallbacks, about 5 ms
per call round trip. Measured compute times are in
[docs/esp32_measurements.md](docs/esp32_measurements.md). For WiFi, copy
`esp32/firmware/src/wifi_secrets.example.h` to `wifi_secrets.h` (gitignored), put
your 2.4 GHz network in it, flash again, read the IP on the serial console
(`pio device monitor`), then use `--host <ip>`.

## File formats

**Requests** (`data/requests.csv`): one call per line, sorted by time.
```
id,time,src,target
0,6,0,9
```

**Output** (`output/allocation_<method>.csv`) has the same first columns, plus
the allocated elevator. There is one `CALL` line per request and one `STOP`
line per stop (`src = target = floor`, with the ids that boarded or alighted):
```
id,time,src,target,elevator,type,boarded,alighted
0,6,0,9,0,CALL,,
,6,0,0,0,STOP,0,
```

## Layout

```
config/       simulation.json            - all parameters
data/         requests.csv               - generated call list
elevator_sim/ config, model, predictor, allocators, simulator, generator,
              io_formats, protocol, gui, cli
esp32/        firmware/ (PlatformIO + Wokwi), emulator/ (g++ build)
docs/         design documents, results, images
scripts/      run_experiments.py         - sensitivity study (mean ± sd over seeds)
tests/        pytest suite (unit, system, CLI, software-in-the-loop)
.github/      CI workflow
output/       simulation outputs (regenerated)
```
