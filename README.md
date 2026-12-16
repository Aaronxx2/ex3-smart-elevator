# Smart Elevator System: end-to-end design (Ex3)

An online **destination-dispatch** allocation system built on the **shared class
contract** ([contract/CONTRACT.md](contract/CONTRACT.md)). It includes:

* an event-driven simulator in continuous time (acceleration, doors, random
  boarding times from the seed, floors skipped by express cars, full cars);
* five allocation algorithms (ours, an ablation and three baselines);
* an animated GUI;
* the algorithm running on an **ESP32**, which receives the contract messages
  over WiFi or USB.

All files and messages follow the contract. A contract config, request list or
algorithm from another student plugs in directly.

![GUI](docs/img/gui.png)

**Result:** we ran 6 scenarios × 10 seeds, comparing algorithms seed by seed
(paired tests). On average journey time (`DROPOFF − ASSIGN`), the ETA
marginal-cost algorithm:

* is **10 to 30 % better than a load-aware nearest-car baseline**, on 10 seeds
  out of 10 in every scenario;
* beats the same predictor without the "delay to others" term by 1 to 2 % at
  light to busy traffic and by 9 to 20 % at heavy traffic (10/10 seeds). They are
  equal on the contract example.

Cars follow directional collective control: nobody rides the wrong way first.
The algorithm sees only the contract messages, so its model of the cars is
approximate. Running the same cost on the real cars (an "oracle") shows that
this approximation costs 1 to 4 % of journey time up to twice the normal
traffic.

On the real ESP32-S3, all 520 calls of the main scenario give **the same output
file as Python, bit for bit**, over WiFi and over USB. See [docs/07_results.md](docs/07_results.md).

## Assignment map

| # | Task | Where |
|---|---|---|
| 1 | Repository | this repo |
| 2 | Optimization problem | [docs/01_problem_definition.md](docs/01_problem_definition.md) |
| 3 | High-level design | [docs/02_high_level_design.md](docs/02_high_level_design.md) |
| 4 | Low-level design (classes, methods) | [docs/03_low_level_design.md](docs/03_low_level_design.md) |
| 5 | Allocation method | [docs/04_allocation_algorithm.md](docs/04_allocation_algorithm.md), `elevator_sim/algorithms.py` |
| 6 | Simulation parameters (JSON) | [config/building.json](config/building.json) (contract), [config/run.json](config/run.json), [docs/05_simulation_parameters.md](docs/05_simulation_parameters.md) |
| 7 | Time-based requests + auto-generator | `elevator_sim/generator.py`, [data/requests.csv](data/requests.csv) (contract `requests.csv`) |
| 8 | Full simulation + GUI | `elevator_sim/simulator.py`, `elevator_sim/car.py`, `elevator_sim/gui.py` |
| 9 | Testing strategy | [docs/06_testing_strategy.md](docs/06_testing_strategy.md), `tests/`: 140 tests, CI on Linux and Windows with Python 3.10 and 3.13, plus a firmware build |
| 10 | Output = request columns + allocation, a row per stop event | `output/output_eta.csv` (contract `output.csv`) |
| 11 | Allocation on the ESP32 over WiFi (+ USB serial) | `esp32/`, [docs/protocol.md](docs/protocol.md), [docs/esp32_measurements.md](docs/esp32_measurements.md) |
| 12 | Conclusions | [docs/07_results.md](docs/07_results.md), [docs/experiments.md](docs/experiments.md) |

## Quick start

Requirements: Python ≥ 3.10 (tkinter included). The simulator only needs the
standard library. `pip install -r requirements-dev.txt` adds:

* matplotlib, for the chart;
* pytest and jsonschema, for the tests;
* pyserial, for the USB link.

```powershell
python -m elevator_sim generate        # -> data/requests.csv
python -m elevator_sim simulate        # eta -> output/output_eta.csv + metrics
python -m elevator_sim compare         # every algorithm + output/comparison.png
python -m elevator_sim gui             # animated replay (space = play / pause)
python -m elevator_sim validate --requests data/requests.csv --output output/output_eta.csv
python -m pytest                       # 140 tests
python scripts/run_experiments.py      # 6 scenarios x 10 seeds -> docs/experiments.md
```

Options:

* `--config`: contract file, default `config/building.json`; any contract config works, e.g. `contract/example.config.json`.
* `--run`: run settings, default `config/run.json`.
* `--requests`, `--out`.
* `--algorithm {round_robin,nearest,nearest_load,eta_own,eta,remote}`.
* `--host`, `--port`, `--serial COMx`: link to the ESP32.

An error prints `error: …` and exits with code 2.

## Contract files

**Requests** (`data/requests.csv`) are sorted by `time_s`, then `request_id`:
```
request_id,time_s,src,dst
R1,6.12,0,8
R2,7.81,0,3
```

**Output** (`output/output_<algorithm>.csv`): the same four columns plus
`elevator_id`, `event` and `floor`. Each request has three rows: `ASSIGN` (the
decision), `PICKUP` and `DROPOFF` (doors open on `src` and `dst`). All rows with
the same `elevator_id`, `floor` and `time_s` describe one stop.
```
request_id,time_s,src,dst,elevator_id,event,floor
R1,6.12,0,8,E1,ASSIGN,0
R2,7.81,0,3,E2,ASSIGN,0
R1,8.12,0,8,E1,PICKUP,0
```

**Exception to "three rows per request" (contract section 12).** When the car
assigned to a passenger arrives full, the passenger calls again with a new id
(contract section 9). We name it after the first call: `R7-r2`, then `R7-r3`...
In that case `R7` has only its `ASSIGN` row. The second call `R7-r2` has its own
`ASSIGN`, `PICKUP` and `DROPOFF` rows. So the file has 3 rows per *delivered
passenger*, plus one extra `ASSIGN` row per re-request. The metrics follow the
`-rN` ids back to the first call: the journey of that passenger is
`DROPOFF(R7-r2) − ASSIGN(R7)`. `validate` recomputes the metrics this way.

## ESP32 part

The algorithm is written once in portable C++ (`esp32/firmware/lib/allocator`):
a line-by-line port of the Python one, with bit-identical doubles. It runs in
three places:

| Mode | How |
|---|---|
| **Real board** (ESP32-S3 tested) | `pip install platformio pyserial`, `cd esp32/firmware; pio run -e esp32-s3 -t upload`, then `--serial COM5` (USB) or `--host <ip>` (WiFi) |
| **PC emulator** (no board) | `powershell -File esp32/emulator/build.ps1`, then `esp32/emulator/esp_emulator.exe --port 5000` |
| **Wokwi** (simulated classic ESP32) | `cd esp32/firmware; pio run -e esp32dev`, then *Wokwi: Start Simulator* (`wokwi.toml` forwards localhost:5000) |

```powershell
python -m elevator_sim ping --serial COM5                       # PONG esp32-elevator-allocator/2.1
python -m elevator_sim simulate --algorithm remote --serial COM5
python -m elevator_sim compare --remote --serial COM5           # remote == local eta, no fallback allowed
python scripts/esp_benchmark.py --serial COM5                   # -> docs/esp32_measurements.md
```

For WiFi:

1. Copy `esp32/firmware/src/wifi_secrets.example.h` to `wifi_secrets.h`. It is git-ignored.
2. Put a 2.4 GHz network in it.
3. Flash again.
4. Read the IP on the serial console (`pio device monitor`).
5. Use `--host <ip>`. The `WIFI` command over USB also gives the IP.

Tested on a home network: 520 calls over WiFi, output identical to Python,
40 to 130 ms per call depending on the signal. Each run starts with `RESET`, so
it never inherits an earlier run's state.

If the ESP becomes unreachable, the call is retried on a new connection, then
decided locally by the same algorithm. Those calls are counted as fallbacks.

## Layout

```
contract/     CONTRACT.md, elevator-contract.schema.json, example.config.json
config/       building.json (contract) and run.json (our settings)
data/         requests.csv                 generated call list
elevator_sim/ contract, config, car, algorithms, simulator, generator,
              io_formats, protocol, transport, gui, cli
esp32/        firmware/ (PlatformIO, Wokwi), emulator/ (g++ build)
docs/         design documents, results, measurements, images
scripts/      run_experiments.py, esp_benchmark.py
tests/        pytest suite (contract, unit, system, CLI, software in the loop)
output/       simulation outputs; output/esp32_s3/ (USB) and output/esp32_s3_wifi/ = runs decided by the real board
```
