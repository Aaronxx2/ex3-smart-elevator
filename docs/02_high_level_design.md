# 2. High-level design

```
 config/building.json  ── contract SimulationConfig (seed + building)
 config/run.json       ── our run settings (traffic, algorithm, ESP link)
          │
          ▼
 ┌──────────────┐ requests.csv ┌───────────────────────────────┐  SimulationConfig (once)  ┌───────────────────────┐
 │  generator   │─────────────►│          simulator            │──────────────────────────►│      algorithm        │
 │ (Poisson,    │  (contract)  │ event-driven, continuous time │  ElevatorState × K        │ (twin of every car,   │
 │  3 periods)  │              │ real cars: random boarding    │  Request ────────────────►│  mean boarding times) │
 └──────────────┘              │ checks every Response         │◄──────────────── Response │                       │
                               └───────────────┬───────────────┘                           │ local Python, or the  │
                                               │ output.csv (contract)                     │ ESP32 over WiFi / USB │
                                               ▼                                           └───────────────────────┘
                               metrics, comparison chart, GUI replay
```

The arrows between the simulator and the algorithm carry **only the contract's
messages**. The algorithm never reads the simulator's memory. So:

* our algorithms (Python or ESP32) work with any contract-compliant simulator;
* our simulator works with any contract-compliant algorithm;
* "local Python" and "ESP32" are interchangeable, and give the same output bit
  for bit (tested).

## Components

| Component | Code | Role |
|---|---|---|
| Contract types | `elevator_sim/contract.py` | `SimulationConfig`, `ElevatorState`, `Request`, `Response`; strict parsing; the 8 rules of section 13 |
| Run settings | `elevator_sim/config.py`, `config/run.json` | traffic profile, algorithm, drain time, passenger weight, ESP link (not contract data, so in a second file) |
| Car model | `elevator_sim/car.py` | motion profile, doors, boarding, capacity, SCAN stop order. Used by the simulator AND by the algorithms |
| Simulator | `elevator_sim/simulator.py` | event loop, re-requests of passengers left behind by a full car, output rows, metrics, GUI frames |
| Algorithms | `elevator_sim/algorithms.py` | twin + resync; `eta` (ours), `eta_own` (ablation), `nearest_load`, `nearest`, `round_robin`; `remote` = PC side of the ESP link |
| ESP32 algorithm | `esp32/firmware/lib/allocator/` | C++ port of the twin and of `eta` (+ JSON reader, contract parser) |
| ESP32 firmware | `esp32/firmware/src/main.cpp` | serves the line protocol over WiFi (TCP 5000) and USB serial |
| PC emulator | `esp32/emulator/` | the same C++ code behind TCP on the PC, for tests without a board |
| Files | `elevator_sim/io_formats.py` | `requests.csv`, `output.csv`, metrics recomputed from an output file |
| Generator | `elevator_sim/generator.py` | time-based request list |
| GUI | `elevator_sim/gui.py` | animated replay (tkinter) |

## Key design decisions

1. **The contract is the only interface.** Everything that crosses a boundary
   is a contract message or a contract file, parsed strictly (extra keys are
   errors, as the contract requires). A second JSON file holds what the
   contract does not cover (traffic, algorithm choice, link settings).
2. **One car model, used three times.** `Car` drives the simulator's real cars,
   the algorithm's twins, and the algorithm's predictions. The rules can
   never disagree; with deterministic boarding (`std = 0`) the twin follows
   the simulation exactly (tested: zero corrections).
3. **Stateful algorithm with a correction loop** (contract section 8). The
   algorithm keeps a twin of each car, advanced with mean boarding times. Before
   every call the simulator sends one `ElevatorState` per car; if the reported
   stop queue differs from the twin's, the twin is re-aligned on the report.
4. **Event-driven simulation in continuous time.** The next event is the end of
   a car phase (motion, doors, boarding) or a call. No time step, no rounding:
   exact motion times with acceleration.
5. **Fair comparison.** Each passenger's boarding time comes from one normal
   draw per call (from the contract seed, in file order), so every algorithm
   faces exactly the same passengers.
6. **ESP32 = algorithm, PC = building.** The ESP32 receives the same messages as
   the Python algorithm and runs a line-by-line C++ port (bit-identical
   doubles). WiFi/TCP is the link of the assignment; the same protocol also
   runs over the USB cable for tests. WiFi rather than BLE: reliable, ordered
   delivery and no MTU limit for the configuration message (~2 KB).
7. **Robust link.** Each run starts with `RESET`. A link lost during a run
   is retried on a new connection: the configuration is sent again, and the
   ESP keeps its state because it is the same building. On the serial port, a
   `SYNC` handshake drops replies left over from an earlier session. A local "shadow" algorithm fed with the same messages decides if
   the ESP is unreachable or answers badly (counted as fallbacks; disabled
   in `compare --remote` so a comparison can never hide an ESP failure).
