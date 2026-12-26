# 3. Low-level design

## Classes

### Simulator, cars and algorithms

```mermaid
classDiagram
    direction TB
    class Simulator {
        +cars: list~Car~
        +algorithm: Algorithm
        +rows: list~OutputRow~
        +run() SimulationResult
    }
    class SimulationResult {
        +rows: list~OutputRow~
        +trips: list~Trip~
        +frames: list~Frame~
        +metrics: Metrics
    }
    class Car {
        +spec: ElevatorSpec
        +floor: int
        +dir: int
        +phase: int
        +t_end: float
        +assign(rider, t)
        +advance(t)
        +fire()
        +position(t) float
        +queue() list~int~
        +clone(keep_rejected) Car
    }
    class Rider {
        +rid: str
        +src: int
        +dst: int
        +bt: float
    }
    class Algorithm {
        <<abstract>>
        +configure(cfg)*
        +on_state(state)*
        +on_request(request)* Response
        +stats() dict
        +close()
    }
    class TwinAlgorithm {
        <<abstract>>
        +cars: list~Car~
        +choose(request, eligible)* Car
        +commit(request, car)
    }
    class RoundRobin {
        +choose(request, eligible) Car
    }
    class Nearest {
        +cost(car, request) float
    }
    class NearestLoad {
        +cost(car, request) float
    }
    class EtaInsertion {
        +cost(car, request) float
    }
    class EtaOwn {
        +cost(car, request) float
    }
    class EtaOracle {
        +bind_true_cars(cars)
    }
    class RemoteAlgorithm {
        +shadow: EtaInsertion
        +ping() str
    }
    class TcpTransport {
        +open()
        +send(line)
        +readline() str
        +close()
    }
    class SerialTransport {
        +open()
        +send(line)
        +readline() str
        +close()
    }

    Simulator --> "1" Algorithm : asks
    Simulator *-- "1..*" Car : simulated cars
    Simulator ..> SimulationResult : creates
    Car o-- "0..*" Rider : onboard, waiting
    Algorithm <|-- TwinAlgorithm
    Algorithm <|-- RemoteAlgorithm
    TwinAlgorithm *-- "1..*" Car : model of each car
    TwinAlgorithm <|-- RoundRobin
    TwinAlgorithm <|-- Nearest
    TwinAlgorithm <|-- EtaInsertion
    Nearest <|-- NearestLoad
    EtaInsertion <|-- EtaOwn
    EtaInsertion <|-- EtaOracle
    RemoteAlgorithm *-- "1" EtaInsertion : local copy
    RemoteAlgorithm ..> TcpTransport : WiFi
    RemoteAlgorithm ..> SerialTransport : USB
```

`EtaInsertion` is our algorithm (`eta`). `EtaOracle` is used only in the
experiments.

### Contract data (`contract.py`)

```mermaid
classDiagram
    direction LR
    class SimulationConfig {
        +seed: int
        +building: Building
        +load(path)$ SimulationConfig
        +from_dict(d)$ SimulationConfig
        +check_rules()
        +check_request(request)
        +check_response(request, response) ElevatorSpec
    }
    class Building {
        +name: str
        +floors: Floors
        +elevators: tuple~ElevatorSpec~
        +metadata: BuildingMetadata
        +lobby: int
    }
    class ElevatorSpec {
        +id: str
        +floors: Floors
        +initial_floor: int
        +max_persons: int
        +max_weight_kg: float
        +serves(src, dst) bool
        +capacity(passenger_weight_kg) int
    }
    class BoardingTime {
        +mean: float
        +std: float
        +min: float
        +sample(z) float
    }
    class Floors {
        +floors: tuple~int~
        +lowest: int
        +highest: int
    }
    class Request {
        +request_id: str
        +time_s: float
        +src: int
        +dst: int
    }
    class Response {
        +request_id: str
        +elevator_id: str
    }
    class ElevatorState {
        +elevator_id: str
        +time_s: float
        +floor: int
        +queue: tuple~int~
        +persons: int
        +load_kg: float
    }

    SimulationConfig *-- "1" Building
    Building *-- "1..*" ElevatorSpec
    Building *-- "1" Floors
    ElevatorSpec *-- "1" Floors
    ElevatorSpec *-- "1" BoardingTime
    Response ..> Request : answers
    Response ..> ElevatorSpec : elevator_id
    ElevatorState ..> ElevatorSpec : elevator_id
```

### Other modules

| Module | Content |
|---|---|
| `config.py` | `RunConfig` (from `config/run.json`), made of `TrafficConfig`, `SimulationSettings` and `EspConfig` |
| `generator.py` | `generate_requests(cfg, run, seed)` |
| `io_formats.py` | reads and writes `requests.csv` and `output.csv`, recomputes the metrics from an output file |
| `protocol.py` | the JSON lines exchanged with the ESP32 |
| `gui.py` | `ReplayApp`, the animated replay |

## The car (`car.py`), shared by simulator and algorithms

Phases and what ends them (`fire()` is called at `t_end`):

| phase | ends when | next |
|---|---|---|
| `MOVING` | arrival at `m_target` (motion profile) | `OPENING` (`door_open_s`) |
| `OPENING` | doors fully open: riders for this floor get off (DROPOFF); the car sets its leaving direction `D = _depart_dir()`; waiting riders of this floor going `D` get on in call order while there is room (PICKUP); dwell = sum of their boarding times | `OPEN` |
| `OPEN` | everybody is in or out; riders going `D` who did not fit are rejected (the simulator makes them call again); riders going the other way keep waiting | `CLOSING` (`door_close_s`) |
| `CLOSING` | doors closed: `_plan` | `OPENING` (a rider for this floor arrived meanwhile), `MOVING` or `IDLE` |
| `IDLE` | a rider is assigned | `_plan` |

`_depart_dir()`: keep the current direction d if there is still work that way
(a rider on board going further, a rider of this floor going d, a pick-up
further on); otherwise the direction of the first caller waiting on this
floor; otherwise turn back (−d) if the car has other work, else no direction.

`_plan` = `_next_stop(floor, dir)` (directional collective control, SCAN). Going
in direction e, the next stop is:

1. the nearest drop-off, or pick-up of a rider going e, ahead of the car (this
   floor included, so the doors reopen for a late rider going e);
2. if there is none, the farthest pick-up ahead, where the car turns round for
   riders going the other way;
3. if there is none, the same search with −e.

A car with no direction goes to the nearest stop (ties: the upper one).
Pick-ups only count while the car is not full. The doors open again if the
next stop is the current floor.

`assign(rider, t)`:

* idle car → `_plan`;
* doors open on the rider's floor, room, and the rider goes the car's way →
  the rider gets on at once (dwell extended by its boarding time);
* moving car and the rider goes the car's way → `_retarget`: the rider's floor
  becomes the new target if it lies ahead, before the current target, and the
  car can still brake (`|f - x|·2a ≥ v²`).

`queue()` is the `ElevatorState.queue`: the floors where the doors will open, in
order, if no new rider comes. It is computed by running a copy of the car until
it is empty (the order does not depend on timing). A test checks it against the
stops the car really makes.

`profile(dist, v0, a, vmax)` returns peak speed and the accelerating /
cruising / braking times, from any start speed v0 (needed to re-target a moving
car). `_sv(t)` gives the distance covered and the speed at time t.

## The algorithms (`algorithms.py`)

`TwinAlgorithm` keeps one `Car` per elevator with mean boarding times:

* `on_state(s)`: advance the twin to `s.time_s`; if its `queue()` equals
  `s.queue` (and, when both are empty, its floor equals `s.floor`) nothing
  changes; otherwise `resync(car, s)`.
* `resync`: keep riders the reported queue still needs; a waiting rider whose
  pick-up floor left the queue but whose destination is in it is taken as on
  board; a stop no known rider explains becomes a *phantom* rider. Motion (the
  report has no speed or door state):
  * twin moving towards the first reported stop → it keeps moving, from the
    reported floor, at its own speed (reduced if needed to stop there);
  * twin doors working on the reported floor → they go on;
  * otherwise → at rest on the reported floor, then `_plan`.
* `on_request(r)`: advance all twins to `r.time_s`, keep the cars that serve
  both floors, `choose`, then `commit` (assign a twin rider) and answer.

`EtaInsertion.cost(car, r) = predict(car, r).sum − predict(car).sum`, where
`predict` runs a clone of the twin (riders who do not fit wait for the next
visit) until it is empty. Details in [04_allocation_algorithm.md](04_allocation_algorithm.md).

`EtaOracle` (experiments only, not a contract algorithm): the same cost as
`eta`, but on copies of the simulator's real cars (exact speed, doors and
boarding times). It measures what the twin's approximation costs.

`RemoteAlgorithm`: starts each run with `RESET` and the configuration; queues
the `ElevatorState` lines, then sends them with the
`Request` and reads one reply per line; validates the `Response`; feeds the
same messages and the ESP's decision to a local `EtaInsertion` shadow.

## The simulator (`simulator.py`)

```
configure the algorithm with the SimulationConfig
heap of calls (time, seq): the input requests
loop:
    next = min(earliest car t_end, earliest call)        (car first on ties)
    stop if nothing left or next > last call + max_drain_s
    record GUI frames up to next (if asked)
    car event  -> car.fire(); PICKUP / DROPOFF rows; a rejected rider calls
                  again now with id "<first id>-r<n>"
    call       -> ElevatorState of every car, Request -> Response, check rule 8,
                  ASSIGN row, give the car a Rider with boarding time
                  max(min, mean + std·z) (z drawn once per passenger)
```

## C++ port (`esp32/firmware/lib/allocator/`)

| file | content |
|---|---|
| `json.h/.cpp` | strict JSON reader (duplicate keys refused, depth limit) |
| `contract.h/.cpp` | `parseConfig` (all rules except 6/8, which need a request), `parseRequest`, `parseState` |
| `car.h/.cpp` | `Car`: line-by-line port of `car.py` (same expression order → same doubles) |
| `dispatcher.h/.cpp` | `Dispatcher::handleLine`: twin, `resync`, `predict`, `eta`; limits (16 KB per line, 1024 riders) |

Built with `-ffp-contract=off` (no fused multiply-add) on the PC and the ESP32,
so the C++ and Python computations are bit-identical.
