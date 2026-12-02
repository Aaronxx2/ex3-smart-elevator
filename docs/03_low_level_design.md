# 3. Low-level design

```mermaid
classDiagram
    class SimConfig {
        +BuildingConfig building
        +ElevatorsConfig elevators
        +TrafficConfig traffic
        +SimulationSettings simulation
        +EspConfig esp
        +load(path)$ SimConfig
        +from_dict(dict)$ SimConfig
        +validate()
    }
    class Request {
        +int id
        +int time
        +int src
        +int dst
        +direction() int
    }
    class Passenger {
        +int id, time, src, dst
        +int elevator
        +int board_time
        +int alight_time
        +wait_time() int
        +journey_time() int
        +from_request(Request)$ Passenger
    }
    class Elevator {
        +int id, floor, dir
        +int moving_left, door_left
        +int capacity, floor_travel_time, stop_time
        +list~Passenger~ onboard
        +list~Passenger~ waiting
        +load() int
        +position() float
        +status() str
        +assign(Passenger)
        +step(t) StopEvent
        +needs_stop() bool
        +choose_direction() int
        +clone() Elevator
    }
    class StopEvent {
        +int time, elevator, floor
        +list~int~ boarded
        +list~int~ alighted
    }
    class Building {
        +int floors, lobby_floor
        +list~Elevator~ elevators
        +from_config(SimConfig)$ Building
        +is_valid_request(Request) bool
    }
    class Allocator {
        <<abstract>>
        +allocate(Request, list~Elevator~, now) Decision
        +close()
    }
    class RoundRobinAllocator
    class NearestCarAllocator {
        +cost(Elevator, Request) float
    }
    class EtaInsertionAllocator {
        +marginal_cost(Elevator, Request) int
    }
    class LoadAwareNearestCarAllocator
    class EtaOwnJourneyAllocator
    class RemoteAllocator {
        +ping() str
        +call(line) str
        +stats() dict
    }
    class Simulator {
        +run() SimulationResult
    }
    class SimulationResult {
        +list~Passenger~ passengers
        +list~StopEvent~ stops
        +list~Frame~ frames
        +Metrics metrics
    }
    Building "1" *-- "K" Elevator
    Elevator o-- Passenger
    Simulator --> Building
    Simulator --> Allocator
    Simulator --> SimulationResult
    Allocator <|-- RoundRobinAllocator
    Allocator <|-- NearestCarAllocator
    Allocator <|-- EtaInsertionAllocator
    Allocator <|-- RemoteAllocator
    NearestCarAllocator <|-- LoadAwareNearestCarAllocator
    EtaInsertionAllocator <|-- EtaOwnJourneyAllocator
    EtaInsertionAllocator ..> Predictor : uses
    Elevator ..> StopEvent : emits
```

## Main public API

### `elevator_sim.config`
| Method | Parameters | Returns |
|---|---|---|
| `SimConfig.load(path)` | path to the JSON | validated `SimConfig` (raises `ConfigError`) |
| `SimConfig.from_dict(d)` | parsed JSON | validated `SimConfig` |

### `elevator_sim.model.Elevator`
| Member | Meaning |
|---|---|
| `step(t) -> StopEvent or None` | Advance one tick. The rules are below. |
| `assign(p)` | Append an allocated passenger to the waiting list. Boarding at a floor is FIFO in allocation (= call) order; ids play no role. |
| `needs_stop()` | Someone must get out here, or an allocated passenger waits here and there is room. |
| `choose_direction()` | SCAN: keep the direction while there are targets ahead; otherwise reverse; from rest, go to the nearest target (tie → up). |
| `clone()` | Independent copy used for what-if predictions. |
| `position`, `status`, `load` | Read-only state for the GUI and the heuristics. |

**`step(t)` rules:**
1. If the doors are open, decrement `door_left`.
2. If the car is moving, decrement `moving_left`. On arrival, stop if needed
   (exchange, then doors open for `stop_time`); otherwise continue without
   losing a tick.
3. If the car is at rest, stop if needed; otherwise choose a direction and
   depart (the departure costs 1 tick).

### `elevator_sim.predictor`
| Function | Returns |
|---|---|
| `predict(e, extra=None, max_ticks)` | `(Σ predicted drop-off ticks of e's passengers + extra, drop-off tick of extra)`, relative to now. Exact. |
| `predict_alight_sum(e, extra=None, max_ticks)` | First element of `predict` |
| `predict_alight_times(e)` | `{passenger_id: tick}`, used by the tests |

### `elevator_sim.allocators`
| Class | `allocate()` returns the car minimising… |
|---|---|
| `RoundRobinAllocator` | nothing: cycles 0,1,…,K-1 (baseline) |
| `NearestCarAllocator` | the distance to `src`, plus a penalty if the car goes the other way (textbook baseline) |
| `LoadAwareNearestCarAllocator` | the above, plus one stop per committed passenger, plus a penalty if the car is committed to capacity (strong baseline) |
| `EtaOwnJourneyAllocator` | the newcomer's own predicted arrival (ablation) |
| `EtaInsertionAllocator` | the **marginal total journey time** (our method) |
| `RemoteAllocator(host, port, timeout_s, retries, retry_interval_s, fallback)` | whatever the ESP32 answers, after validation; with retries and local fallback |
| `make_allocator(name, cfg)` | factory |

### `elevator_sim.simulator`
`simulate(cfg, requests, allocator, record_frames=True) -> SimulationResult`.
It rejects requests with a negative time, a duplicate id or invalid floors
(`ValueError`), and an allocator answer naming a car that does not exist
(`AllocationError`). The `Metrics` include `requests` (input),
`delivered`, `undelivered`, `avg_wait`, `avg_journey`, `p95_journey`,
`max_journey`, `total_journey`, `total_stops`, `floors_travelled`,
`allocation_ms_avg` and `allocator_stats`. The wait and journey statistics
cover delivered passengers only, so `undelivered` is reported separately.

### `elevator_sim.generator`
`generate_requests(cfg, seed=None) -> list[Request]`: a Poisson process per
traffic period, with up / down / inter-floor mix.

### `elevator_sim.io_formats`
`write_requests`, `read_requests`, `write_output`, `read_output`. The formats
are described in the README.

### C++ (`esp32/firmware/lib/allocator/allocator.h`)
```cpp
int64_t predictAlightSum(Car car, const Params& p);
int64_t marginalCost(const Car& car, const Request& r, const Params& p);
Decision allocate(const std::vector<Car>& cars, const Request& r, const Params& p);
std::string handleLine(const std::string& line, const char* firmwareId);
```
