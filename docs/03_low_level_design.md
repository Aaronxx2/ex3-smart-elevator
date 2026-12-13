# 3. Low-level design

## Classes

```
contract.py                                   config.py
 ├ Floors(floors, as_range)                    ├ RunConfig(traffic, simulation, esp)
 ├ BoardingTime(mean, std, min).sample(z)      ├ TrafficConfig / TrafficPeriod / TrafficMix
 ├ ElevatorSpec(id, floors, ..., boarding)     ├ SimulationSettings(algorithm, max_drain_s,
 │    serves(src, dst), capacity(weight)       │     passenger_weight_kg, frame_interval_s)
 ├ Building(name, floors, elevators, metadata) └ EspConfig(host, port, timeout_s, retries,
 ├ SimulationConfig(seed, building)                  retry_interval_s, fallback, transport, ...)
 │    from_dict / load / check_rules
 │    check_request (rule 6) / check_response (rule 8)
 ├ Request / Response / ElevatorState   (from_dict, to_dict: strict)
 └ ContractError(ValueError)

car.py                                        algorithms.py
 ├ Rider(rid, src, dst, bt, t_call, origin)    ├ Algorithm (ABC): configure / on_state / on_request
 ├ profile(dist, v0, a, vmax), travel_time     ├ TwinAlgorithm: cars (twins), resync, commit,
 ├ scan_order(stops, ref, dir)                 │    choose(r, eligible) -> Car   (abstract)
 └ Car                                         │   ├ RoundRobin
     phase: IDLE | MOVING | OPENING | OPEN |   │   ├ Nearest ── NearestLoad
            CLOSING, t_end, now, dir, floor    │   └ EtaInsertion ── EtaOwn
     onboard, waiting (call order)             ├ predict(car, extra) -> (Σ drop-off times, extra's)
     motion segment m_*                        ├ resync(car, state)
     fire()   end the current phase            └ RemoteAlgorithm (TCP / serial, shadow EtaInsertion)
     advance(t), assign(rider, t)
     position(t), last_floor(t), queue()       simulator.py
     clone(keep_rejected)                       ├ Simulator(cfg, run, requests, algorithm).run()
                                                ├ OutputRow, Trip, Metrics, Frame, SimulationResult
io_formats.py   generator.py   gui.py           └ AllocationError
protocol.py (dumps, decode_response)   transport.py (TcpTransport, SerialTransport)
```

## The car (`car.py`), shared by simulator and algorithms

Phases and what ends them (`fire()` is called at `t_end`):

| phase | ends when | next |
|---|---|---|
| `MOVING` | arrival at `m_target` (motion profile) | `OPENING` (`door_open_s`) |
| `OPENING` | doors fully open: riders for this floor get off (DROPOFF), waiting riders of this floor get on in call order while there is room (PICKUP); dwell = sum of their boarding times | `OPEN` |
| `OPEN` | everybody is in or out; riders who did not fit are rejected (the simulator makes them call again) | `CLOSING` (`door_close_s`) |
| `CLOSING` | doors closed: `_plan` | `OPENING` (a rider for this floor arrived meanwhile), `MOVING` or `IDLE` |
| `IDLE` | a rider is assigned | `_plan` |

`_plan` (SCAN / collective control): stops = destinations of riders on board,
plus pick-up floors of waiting riders if the car is not full. Keep going in the
current direction while there are stops ahead (nearest first); otherwise go to
the nearest stop (ties: the upper one).

`assign(rider, t)`: idle car → `_plan`; doors open on the rider's floor and room
→ the rider gets on at once (dwell extended by its boarding time); moving car
→ `_retarget`: the rider's floor becomes the new target if it lies ahead,
before the current target, and the car can still brake
(`|f - x|·2a ≥ v²`).

`queue()` is the `ElevatorState.queue`: stops in visiting order from the current
target (moving) or floor (stopped), via `scan_order`.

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
  board; a stop no known rider explains becomes a *phantom* rider; the car is
  put at rest on the reported floor, heading to the first stop of the queue.
* `on_request(r)`: advance all twins to `r.time_s`, keep the cars that serve
  both floors, `choose`, then `commit` (assign a twin rider) and answer.

`EtaInsertion.cost(car, r) = predict(car, r).sum − predict(car).sum`, where
`predict` runs a clone of the twin (riders who do not fit wait for the next
visit) until it is empty. Details in [04_allocation_algorithm.md](04_allocation_algorithm.md).

`RemoteAlgorithm`: queues the `ElevatorState` lines, then sends them with the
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
