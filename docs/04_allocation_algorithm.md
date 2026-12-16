# 4. The allocation method: ETA marginal-cost insertion

## Idea

When a call arrives, try it on every car that serves both floors and keep the
car whose total cost increases least:

```
cost(car) = Σ predicted drop-off times of the car's riders WITH the new one
          − Σ predicted drop-off times WITHOUT it
          = the new passenger's own trip
          + the delay the extra stop causes to every rider already given to that car
```

The call times are fixed, so this is exactly the increase of the total journey
time J of the contract. Choosing the minimum is a greedy step on J. Ties go to
the first car of the config.

`eta_own` (ablation) only counts the new passenger's own predicted arrival.
Comparing it with `eta` measures what the "delay to others" term brings.

## Prediction

The algorithm keeps a twin of every car (`Car` with mean boarding times, see
[03_low_level_design.md](03_low_level_design.md)). `predict` clones a twin and
runs its event loop until it is empty, adding up drop-off times. The prediction
uses the same code as the simulated cars, so it includes:

* acceleration, cruising and braking between stops (and re-targeting a
  moving car if it can still brake);
* door opening and closing times;
* boarding and alighting with mean times, in call order, with the capacity
  (a rider who does not fit waits for the next visit in a prediction);
* the directional stop order (SCAN): riders going the other way wait for the
  return pass, so a call against the car's direction is correctly expensive;
* phantom riders for stops reported by the car that the algorithm cannot
  explain.

What it cannot know: future calls, and the actual (random) boarding times. The
second is corrected by the `ElevatorState` reports (resync).

## Pseudo-code

```
on_request(r):
    for car in cars: car.advance(r.time)          # twin up to now
    best = None
    for car in cars that serve r.src and r.dst:
        base = predict(car)                       # Σ drop-off times, no new rider
        new  = predict(car + rider r)
        cost = new − base   (INFEASIBLE if a prediction does not end in 10^6 s)
        if best is None or cost < best.cost: best = car
    best.assign(rider r with mean boarding time)
    return Response(r.request_id, best.id)

on_state(s):
    car.advance(s.time)
    if car.queue() != s.queue (or both empty and floors differ): resync(car, s)
```

## Complexity

One prediction processes about 4 events per stop. A car with P riders has at
most 2P stops, and each event scans its riders. So one prediction costs
O(P²) in the worst case, and a call costs O(K·P²) for K eligible cars. Because
the model jumps from event to event (no time step), the floor count does not
matter.

Measured on the PC emulator (C++, `-O2`, `scripts/esp_benchmark.py`):

| case | compute per call |
|---|---|
| typical: 4 cars, 20 riders, 21 floors | 0.02 ms |
| busy: 4 cars, 160 riders | 0.07 ms |
| 16 cars, 512 riders | 0.15 ms |
| 1 car of 1 person, 255 riders | 0.50 ms |
| worst found: 1 car of 1 person, 1000 riders, 2001 floors | 3.8 ms |

The real ESP32-S3 figures are in [esp32_measurements.md](esp32_measurements.md).
In the simulations Python takes about 0.1 ms per call (4 state reports + 1 decision).

## Why not something else?

| Method | Problem |
|---|---|
| Round robin | Ignores positions and loads. |
| Nearest car | Ignores load: a busy car near the caller looks attractive; worst under heavy traffic. |
| Nearest car + load | A rough estimate of the delay; no capacity or timing model. |
| Own arrival time only (`eta_own`) | Good when cars are lightly loaded; ignores the delay imposed on others, so it loses as traffic grows. |
| Exact optimisation (MILP, re-planning all calls) | NP-hard, too slow for a microcontroller, and final assignments prevent re-planning anyway. |
| Learning-based | Needs training data and is hard to verify; not needed for a clear gain here. |

## Limitations and possible extensions

* Greedy and myopic: it does not anticipate future calls (e.g. sending an idle
  car back to the lobby before the morning peak).
* It optimises the mean journey time; a weight on waiting time or a fairness
  term could be added to the cost.
* The car rules (directional SCAN) are fixed; an algorithm
  that also chooses the stop order could do better.
