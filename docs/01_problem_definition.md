# 1. The optimization problem

## Setting

* A building with floors `0 … N-1` (floor `L` = lobby) and `K` elevator cars.
* Each car `k` has a capacity `C` (people), needs `τ_f` seconds to travel one
  floor and stays `τ_s` seconds at each stop (doors open, boarding, doors close).
* **Destination dispatch**: a passenger does not press "up/down"; at time `t_i`
  they enter their destination `d_i` on a keypad / app at their floor `s_i`.
  A call is therefore the triple `r_i = (t_i, s_i, d_i)`.
* The system must answer **immediately** with a car id `a_i ∈ {0..K-1}`. This
  answer is final, because the passenger is told "go to car B" and walks to it.

## Decision variables

`a_i` = the car allocated to request `i`, chosen **online**: at time `t_i`, using
only the current state of the cars and the requests `r_1 … r_i`. Future calls
are unknown.

## Objective

The assignment defines the waiting time as *"the time between calling an elevator
and getting to the destination"*. We call this the **journey time**:

```
J_i = alight_i − t_i          (= wait_i + ride_i, where wait_i = board_i − t_i)
```

and minimise the total (equivalently, the average) journey time:

```
minimise  Σ_i J_i(a_1, …, a_n)
```

We also report the pure waiting time (`board − call`), the 95th percentile and
the maximum journey time, because a good average must not hide passengers
who wait forever (fairness).

## Constraints

1. Each request is served by exactly one car, and it is the allocated one.
2. Car load ≤ `C` at all times. A person who cannot board waits for the next visit.
3. Physics: a car moves at most one floor per `τ_f`, stops cost `τ_s`, and a car
   only reverses when there is nothing left to serve in its current direction
   (collective/SCAN control, as in real controllers).
4. Pickup happens before drop-off: `t_i ≤ board_i < alight_i`.
5. Online: `a_i` may depend only on information available at `t_i`.

## Why it is hard

The offline version, where all calls are known in advance, is a variant of the
capacitated *dial-a-ride / vehicle-routing problem with time windows*. That
problem is NP-hard. On top of that, the real problem is online, so even an
optimal offline solver cannot be used. We therefore use a fast **greedy
marginal-cost heuristic** with an exact forward model of the cars (see
[04_allocation_algorithm.md](04_allocation_algorithm.md)).

## Discrete-time model

Time advances in ticks of 1 second; `τ_f`, `τ_s` are integers. Integer time
makes the simulation deterministic and reproducible. It also lets the Python
simulator and the C++ ESP32 code produce **bit-identical** decisions.
