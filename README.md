# Smart Elevator System (Ex3)

In a building with several elevators, a passenger enters their destination
floor **before** getting in. The system must choose one elevator immediately,
without knowing the future calls. The goal is to minimize the time between the
call and the arrival at the destination.

This project contains:

* a **simulator** of the building, with an animated GUI;
* **our allocation algorithm**, called `eta`, and four other algorithms to
  compare it with;
* the same algorithm running on an **ESP32**, connected to the PC simulator over
  WiFi.

![GUI](docs/img/gui.png)

## How the algorithm works

For each elevator that serves both floors, `eta` predicts what happens if it
takes the new passenger:

```
cost = travel time of the new passenger, from call to arrival
     + extra delay for the passengers already assigned to this elevator
```

The elevator with the lowest cost gets the passenger.

This also **groups passengers going to the same floor**. A stop the elevator
already makes costs almost nothing more, while a new stop delays everybody.
Details: [docs/04_allocation_algorithm.md](docs/04_allocation_algorithm.md).

## Architecture

The simulator plays the building and the algorithm takes the decisions. They
only exchange messages, so the algorithm can run in Python or on the ESP32
without any change in the simulator.

```mermaid
flowchart LR
    CFG["Settings (JSON)<br/>config/building.json<br/>config/run.json"]
    GEN["Request generator<br/>generator.py"]
    SIM["Building simulator<br/>simulator.py, car.py<br/>cars, doors, passengers"]
    ALG["Allocation algorithm<br/>algorithms.py<br/>eta + 4 others"]
    ESP["ESP32 board<br/>esp32/firmware<br/>eta in C++"]
    OUT["Results<br/>output/*.csv<br/>metrics, chart"]
    GUI["Animated GUI<br/>gui.py"]

    CFG --> GEN
    CFG --> SIM
    GEN -->|requests.csv| SIM
    SIM -->|"car states + request"| ALG
    ALG -->|"chosen elevator"| SIM
    ALG <-.->|"WiFi or USB"| ESP
    SIM --> OUT
    SIM --> GUI
```

* The class diagrams are in [docs/03_low_level_design.md](docs/03_low_level_design.md).
* The sequence diagram of one call is in [docs/02_high_level_design.md](docs/02_high_level_design.md).

## Results

Average time from call to arrival, in seconds, over 10 different request lists:

| Algorithm | How it chooses | Normal traffic | Double traffic |
|---|---|---|---|
| `round_robin` | each elevator in turn | 58.5 | 169.2 |
| `nearest` | the closest elevator | 50.0 | 282.5 |
| `nearest_load` | the closest, counting the passengers it already has | 43.3 | 79.7 |
| `eta_own` | the earliest arrival for the new passenger only | 36.6 | 67.0 |
| **`eta` (ours)** | the lowest total cost, as above | **36.1** | **60.9** |

* `eta` beats `nearest_load` on all 10 lists, in all 6 scenarios we tested, by
  10 to 30 %.
* Counting the delay for the other passengers (`eta` against `eta_own`) helps
  most in heavy traffic: 9 % better at double traffic. In normal traffic the
  gain is about 1 %, too small to be certain with 10 lists.

Full results and conclusions: [docs/07_results.md](docs/07_results.md).

## Run it

You need Python 3.10 or newer, with tkinter for the GUI. Run every command from
the project folder.

```powershell
python -m elevator_sim generate    # create the request list: data/requests.csv
python -m elevator_sim simulate    # run our algorithm: output/output_eta.csv
python -m elevator_sim compare     # run the five algorithms on the same requests
python -m elevator_sim gui         # watch the simulation (space = play / pause)
```

Useful options:

* `--config FILE`: another building, for example `contract/example.config.json`;
* `--requests FILE`: another request list;
* `--algorithm NAME`: another algorithm, for `simulate` and `gui`.

Add `--help` after a command to see all its options.

To run the tests:

```powershell
pip install -r requirements-dev.txt
python -m pytest
```

## Files and formats

The project uses the JSON and CSV formats shared by the class
([contract/CONTRACT.md](contract/CONTRACT.md)), so buildings and request lists
from other students work directly.

**Requests** (input), one line per call:

```
request_id,time_s,src,dst
R1,6.12,0,8
```

**Output**, the same columns plus the chosen elevator and the event:

```
request_id,time_s,src,dst,elevator_id,event,floor
R1,6.12,0,8,E1,ASSIGN,0
R1,8.12,0,8,E1,PICKUP,0
```

Each passenger has three lines: `ASSIGN` (elevator chosen), `PICKUP` (gets in)
and `DROPOFF` (arrives). If the elevator arrives full, the passenger calls again
with a new id: `R7` becomes `R7-r2`. Their time still counts from the first call.

## ESP32

The PC simulates the building. For each call, it sends the state of the
elevators and the request to the ESP32, which answers with the chosen elevator.
The algorithm on the board is a C++ version of the Python one.

We tested it on a real ESP32-S3: for the 520 calls of the main scenario, the
board gives **exactly the same output file** as Python, over WiFi and over USB.

**1. Set the WiFi network.** Copy `esp32/firmware/src/wifi_secrets.example.h` to
`wifi_secrets.h` in the same folder, and write your 2.4 GHz network in it. Git
ignores this file.

**2. Flash the board and read its IP address:**

```powershell
pip install platformio pyserial
pio run -d esp32/firmware -e esp32-s3 -t upload
pio device monitor -d esp32/firmware
```

**3. Close the monitor, then run the simulation with the board:**

```powershell
python -m elevator_sim ping --host <ip>
python -m elevator_sim simulate --algorithm remote --host <ip>
```

To use the USB cable instead of WiFi, replace `--host <ip>` with `--serial COM5`
(your port number may differ).

**Without a board**, a small PC program runs the same C++ code. The automatic
tests use it too. It needs g++:

```powershell
powershell -File esp32/emulator/build.ps1
esp32/emulator/esp_emulator.exe --port 5000
```

Then, in a second terminal: `python -m elevator_sim simulate --algorithm remote`.

Messages and error handling: [docs/protocol.md](docs/protocol.md). Response times
on the board: [docs/esp32_measurements.md](docs/esp32_measurements.md).

## Where each task is

| # | Task | Where |
|---|---|---|
| 1 | Repository | this repo |
| 2 | Optimization problem | [docs/01_problem_definition.md](docs/01_problem_definition.md) |
| 3 | High-level design | [docs/02_high_level_design.md](docs/02_high_level_design.md) |
| 4 | Low-level design | [docs/03_low_level_design.md](docs/03_low_level_design.md) |
| 5 | Allocation method | [docs/04_allocation_algorithm.md](docs/04_allocation_algorithm.md), [algorithms.py](elevator_sim/algorithms.py) |
| 6 | Simulation parameters (JSON) | [docs/05_simulation_parameters.md](docs/05_simulation_parameters.md), [building.json](config/building.json), [run.json](config/run.json) |
| 7 | Request list and generator | [requests.csv](data/requests.csv), [generator.py](elevator_sim/generator.py) |
| 8 | Simulation and GUI | [simulator.py](elevator_sim/simulator.py), [car.py](elevator_sim/car.py), [gui.py](elevator_sim/gui.py) |
| 9 | Testing strategy | [docs/06_testing_strategy.md](docs/06_testing_strategy.md), [tests/](tests) |
| 10 | Simulator output | [output_eta.csv](output/output_eta.csv) |
| 11 | Algorithm on the ESP32 | [esp32/](esp32), [docs/protocol.md](docs/protocol.md) |
| 12 | Conclusions | [docs/07_results.md](docs/07_results.md) |
