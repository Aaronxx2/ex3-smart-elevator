# 2. High-level design

The goal is to **simulate** allocation methods on a PC and to **run** the chosen
method on a microcontroller (ESP32), with one design that serves both.

```mermaid
flowchart LR
    subgraph PC["PC - Python package elevator_sim"]
        CFG["simulation.json<br/>(parameters)"] --> GEN["Request generator"]
        GEN --> REQ["requests.csv<br/>time,src,target"]
        REQ --> SIM["Simulator<br/>(Building + Elevators)"]
        CFG --> SIM
        SIM <--> ALLOC{{"Allocator<br/>(strategy)"}}
        SIM --> OUT["allocation_*.csv<br/>CALL + STOP lines"]
        SIM --> GUI["Tk GUI<br/>(animated replay)"]
        SIM --> MET["metrics / comparison.png"]
    end
    ALLOC -- "local: round_robin / nearest / eta" --- ALLOC
    ALLOC -- "remote: ALLOC line over TCP" --> NET(("WiFi / TCP<br/>port 5000"))
    subgraph MCU["ESP32 (or PC emulator / Wokwi)"]
        NET --> FW["Firmware main.cpp<br/>WiFi server"]
        FW --> LIB["allocator.cpp<br/>(portable C++)"]
    end
```

## Components

| Component | Responsibility | Where |
|---|---|---|
| **Configuration** | Load and validate every simulation parameter from one JSON file | `elevator_sim/config.py`, `config/simulation.json` |
| **Request generator** | Produce a reproducible, time-based call list from the traffic profile | `elevator_sim/generator.py` |
| **Domain model** | `Request`, `Passenger`, `Elevator` (physics and control rules), `Building` | `elevator_sim/model.py` |
| **Predictor** | Exact what-if replay of a car's future, used by the allocator | `elevator_sim/predictor.py` |
| **Allocators** | Strategy interface: 2 baselines, 1 strong baseline, our method and its ablation, plus 1 remote proxy | `elevator_sim/allocators.py` |
| **Simulator** | Tick loop: allocate new calls, step the cars, record events and frames, compute metrics | `elevator_sim/simulator.py` |
| **I/O** | CSV request list and CSV allocation output | `elevator_sim/io_formats.py` |
| **GUI** | Animated replay with controls and live metrics | `elevator_sim/gui.py` |
| **CLI** | `generate`, `simulate`, `compare`, `gui`, `ping` | `elevator_sim/cli.py` |
| **Protocol** | ASCII line protocol PC ⇄ ESP32 | `elevator_sim/protocol.py`, [protocol.md](protocol.md) |
| **ESP32 firmware** | WiFi TCP server; answers each ALLOC with a car | `esp32/firmware/src/main.cpp` |
| **Portable allocator (C++)** | Same rules and algorithm as Python, no OS dependency | `esp32/firmware/lib/allocator/` |
| **ESP32 emulator** | The same C++ code behind the same TCP protocol, running on the PC | `esp32/emulator/` |

## Key design decisions

1. **Strategy pattern for allocation.** The simulator only knows the
   `Allocator.allocate(request, cars, now)` interface. Comparing methods, or
   moving the decision to the ESP32, therefore needs no change in the simulator
   (`RemoteAllocator` is just another strategy).
2. **One source of truth for the car behaviour.** `Elevator.step()` is used by
   the simulator *and* by the predictor, and it is ported line by line to C++.
   A test checks that the ESP32 code makes identical decisions.
3. **Stateless microcontroller.** Every `ALLOC` message carries the full
   snapshot of the cars, so the ESP32 holds no state that could drift. This is
   what makes the link robust, and `RemoteAllocator` uses it as follows:
   * a failed exchange (timeout, reset, reboot) is retried on a fresh connection,
     up to `esp.retries` times;
   * every reply is checked: the request id must match and the car must exist;
   * if the board stays unreachable, the call is decided locally by the same
     algorithm and the link is retried after `esp.retry_interval_s`. The
     counters `fallbacks` and `reconnects` are printed with the metrics.
     `compare --remote` disables the fallback, so a comparison cannot hide a
     failure.

   * a snapshot too large for the board (more than 512 people in the building)
     is not sent: it is decided locally and counted apart as `over_limit`.

   A test kills and restarts the emulator in the middle of a run: the
   simulation completes, reconnects, and keeps decisions identical to the local
   ones. The ESP32 validates every message against fixed limits (16 cars, 512
   passengers, 16 KB per line, bounded prediction horizon). A malformed message
   gets `ERR`, and memory use is bounded. **CPU time is bounded but not
   small in the worst case.** A valid but pathological message (1 car of
   capacity 1, 511 passengers, 1000 floors) takes 193 ms on the PC emulator
   and **40 s on the real ESP32-S3** (measured). The PC times out after 2 s
   and decides locally; the board answers late and the late reply is
   discarded with the connection. Realistic loads take 4 to 17 ms on the board
   (see [esp32_measurements.md](esp32_measurements.md)).
4. **WiFi/TCP rather than BLE.** TCP gives reliable, ordered delivery and has
   no MTU limit (a snapshot can exceed the default 20-byte BLE MTU). It works
   from any language and also works in the Wokwi simulator through port
   forwarding.
5. **Discrete time, integer arithmetic.** This makes runs deterministic and
   lets the Python and C++ results match exactly.
6. **No ESP32 board available → emulator.** The firmware is split into a
   transport layer (`main.cpp`, Arduino WiFi) and a pure C++ library. The PC
   emulator reuses the library unchanged with a socket transport, and a Wokwi
   project (`diagram.json`, `wokwi.toml`) runs the real firmware binary in a
   simulated ESP32.
