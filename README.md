# Smart Elevator System: end-to-end design (Ex3)

An online **destination-dispatch** allocation system for a building with several
elevators. It includes a reproducible simulator, three allocation methods, an
animated GUI, and an **ESP32 implementation** of the allocator that talks to the
simulator over WiFi (with a PC emulator and a Wokwi project for running it
without a board).

![GUI](docs/img/gui.png)

**Result:** the ETA marginal-cost allocator cuts the average call-to-arrival
time by **28 %** compared with the classic "nearest car" rule (64 s vs 90 s),
and by **45 %** in heavy traffic. The ESP32 code makes exactly the same
decisions as the Python simulator. See [docs/07_results.md](docs/07_results.md).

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
| 9 | Testing strategy | [docs/06_testing_strategy.md](docs/06_testing_strategy.md), `tests/` (45 tests) |
| 10 | Output = request list + allocation + one line per stop | `output/allocation_eta.csv` (format below) |
| 11 | Allocation on ESP32 over WiFi | `esp32/firmware/`, `esp32/emulator/`, [docs/protocol.md](docs/protocol.md) |
| 12 | Conclusions | [docs/07_results.md](docs/07_results.md) |

## Quick start

Requirements: Python ≥ 3.10 (tkinter is included), plus
`pip install -r requirements.txt` (pytest, matplotlib).

```powershell
python -m elevator_sim generate              # config/simulation.json -> data/requests.csv
python -m elevator_sim simulate              # ETA allocator -> output/allocation_eta.csv + metrics
python -m elevator_sim compare               # all allocators + output/comparison.png
python -m elevator_sim gui                   # animated replay (space = play/pause)
python -m pytest                             # 45 tests
```

Options: `--config`, `--requests`, `--allocator {eta,nearest,round_robin,remote}`,
`--out`, `--gui`, `--host`, `--port`.

## ESP32 part

The allocator is written once in portable C++ (`esp32/firmware/lib/allocator`)
and runs in three ways:

| Mode | How |
|---|---|
| **PC emulator** (no board needed) | `powershell -File esp32/emulator/build.ps1`, then `esp32/emulator/esp_emulator.exe --port 5000` |
| **Wokwi** (simulated ESP32) | VS Code + PlatformIO + the Wokwi extension: `cd esp32/firmware; pio run`, then *Wokwi: Start Simulator* (`wokwi.toml` forwards localhost:5000) |
| **Real ESP32** | Put your WiFi in `esp32/firmware/src/wifi_config.h`, run `pio run -t upload`, and set `esp.host` to the IP printed on the serial monitor |

Then, from the PC:

```powershell
python -m elevator_sim ping                        # PONG esp32-elevator-allocator/1.0
python -m elevator_sim simulate --allocator remote # every call is decided by the ESP32
python -m elevator_sim compare --remote            # remote results == local eta results
```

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
scripts/      run_experiments.py         - sensitivity study
tests/        pytest suite
output/       simulation outputs (regenerated)
```
