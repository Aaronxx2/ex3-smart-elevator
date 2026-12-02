# 4. The allocation method: ETA marginal-cost insertion

## Idea

When a call `r = (t, s, d)` arrives, try giving it to every car `k`, and ask:
*by how much does the total journey time of everybody served by `k` grow?*

```
cost_k(r) = Σ_{p ∈ P_k ∪ {r}} alight_p   −   Σ_{p ∈ P_k} alight_p
          = J_r (the newcomer's own journey) + Σ_{p ∈ P_k} delay_p (the delay it causes to others)
```

The call goes to `argmin_k cost_k(r)`; ties go to the lowest car id. Because
the objective is Σ J_i, this is a **greedy step on the global objective**:
every allocation is the locally optimal one given everything known now.

## Exact prediction of `alight_p`

`alight_p` is computed by **replaying the car's own control rules**
(`Elevator.step`) on a clone of the car, with no new calls, until it is empty.
The prediction is therefore exact, not an approximation: the test
`test_prediction_equals_reality_on_random_states` checks this on random
mid-simulation states. It automatically accounts for:

* the stops already planned (a call on the way costs only `τ_s`, or 0 if the car
  already stops there);
* **grouping** of people going to the same floor, which is the core benefit of
  destination dispatch. A second person lobby → 7 joining a car that already
  goes lobby → 7 adds no stop, so their marginal cost is minimal (see the test
  `test_eta_groups_passengers_with_the_same_destination`);
* capacity (a full car cannot pick up, so the newcomer waits for its next visit,
  which costs a lot);
* the SCAN order (a car going up will finish its upward sweep first).

## Pseudo-code

```
allocate(r, cars):
    best = None
    for k in cars:                       # K cars
        base   = predict(k)              # Σ alight of current passengers
        withR  = predict(k + r)          # same, with r added as "waiting"
        cost   = withR - base
        if best is None or cost < best.cost: best = (k, cost)
    return best

predict(car):                           # replay of Elevator.step
    t = 0; total = 0
    while car has passengers:
        if doors open : t += door_left;  door_left = 0          # skip in O(1)
        elif moving and moving_left > 1: t += moving_left-1; moving_left = 1
        else: dropped = car.step(t); total += t * dropped; t += 1
    return total
```

## Complexity

The skips make one prediction cost `O(F + S)` iterations, where F is the number
of floors travelled and S the number of stops, times `O(P)` for the passenger
scans. A call therefore costs `O(K · (F + S) · P)`. With 4 cars and 20 floors,
the measured cost is **≈ 0.4 ms in Python** and **≈ 0.06 ms in C++ on the PC
emulator**. It has **not been measured on an ESP32**, because no board was
available. The firmware returns the computation time in every reply
(`compute_us`), so it can be measured directly. The work is bounded on the
board by the message limits (16 cars, 512 passengers) and by `max_ticks`.

## Why not something else?

| Method | Problem |
|---|---|
| Round robin | Ignores positions: high waiting time. |
| Nearest car (textbook) | Greedy on distance only. It ignores load, overloads one car, and produces long tails (p95 / max). |
| Load-aware nearest car | Better, but it estimates the cost of other passengers with a rule of thumb (one stop each). |
| ETA, own journey only (`eta_own`) | Same predictor, but it ignores the delay imposed on others. It gets the shortest waits but longer journeys (ablation in [07_results.md](07_results.md)). |
| Exact MILP / dial-a-ride | NP-hard and offline (needs future calls). Not suitable for a microcontroller. |
| Reinforcement learning | Needs training data and a model; it is opaque and hard to run on an ESP32. |
| **ETA insertion (ours)** | Online, exact local model, deterministic, tiny memory, easy to port to C++. |

## Limitations and possible extensions

* It is greedy: it does not anticipate future calls. An extension is
  *parking/zoning*: send idle cars to the lobby during the up-peak.
* Allocations are final (as with real destination dispatch). Re-allocating
  waiting passengers is possible in conventional systems, but not here.
* The cost could add weights, for example a penalty on very long waits to
  improve fairness, or energy (floors travelled).
