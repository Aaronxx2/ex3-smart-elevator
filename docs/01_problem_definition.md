# 1. The optimization problem

## Setting

A building with a set of floors (basements allowed) and K elevators, described
by the shared class contract ([contract/CONTRACT.md](../contract/CONTRACT.md)).
Each elevator has its own served floors (an express car can skip floors), its
own capacity (persons and weight), speed, acceleration, door times and
boarding-time distribution.

Passengers use **destination dispatch**: at time `t_r` a passenger on floor
`src_r` enters the destination `dst_r` on a panel (a `Request`). The system
must answer at once with one elevator (a `Response`). The assignment is final.

The problem is **online**: a decision is taken when a call arrives, knowing the
past and the present (where the cars are, who they already carry or must pick
up), never the future calls.

## Decision variables

For every request r: the elevator `e(r)`, chosen among the elevators that stop
at both `src_r` and `dst_r` (contract rule 8). The order in which a car serves
its stops is not a decision of the algorithm: the cars follow a fixed
collective-control rule (SCAN, see [03_low_level_design.md](03_low_level_design.md)).

## Objective

The contract's measure (section 12):

```
wait_r    = PICKUP_r  - ASSIGN_r
journey_r = DROPOFF_r - ASSIGN_r          (ASSIGN_r = t_r)

minimise  J = Σ_r journey_r              (equivalently, the average journey time)
```

`PICKUP` and `DROPOFF` are the moments the doors are fully open on `src_r` and
`dst_r`. A passenger who could not get on a full car calls again (contract
section 9); the journey is still counted from the first call.

The 95th percentile and the maximum of the journey time are reported too:
minimising the mean alone could starve a few passengers.

## Constraints

* A car stops only at its served floors; a request may only go to a car that
  serves both its floors (rule 8).
* Capacity: at most `min(max_persons, ⌊max_weight_kg / 75 kg⌋)` people on board
  (the contract gives no passenger weight; 75 kg is our assumption).
* Motion (contract section 7): constant acceleration `a` up to `v_max`, cruise,
  braking at `a`. A car stops at rest on a floor; it can add a stop ahead of
  it only if it can still brake (distance ≥ v² / 2a).
* A stop: doors open (`door_open_s`), passengers get off then on, each taking
  a boarding time drawn from a normal law `N(mean, std)` clamped at `min`,
  doors close (`door_close_s`).
* **Direction:** at a stop the car first decides which way it will leave
  (the way it was going if it still has stops that way, otherwise the way of
  the first caller waiting on that floor). Only passengers going that way get
  on, in call order, while there is room. A passenger going the other way
  waits for the return pass: nobody rides the wrong way first.
* Stop order: directional collective control (SCAN), see
  [03_low_level_design.md](03_low_level_design.md).

## Why it is hard

* Online: a decision that is good now can be bad when the next calls arrive.
* Coupled: giving a passenger to a car delays everybody already assigned to
  it (one more stop: doors, boarding, braking and accelerating again).
* Even offline (all calls known), assigning calls to cars with capacities and
  stop sequences is a vehicle-routing problem with time windows (NP-hard).
* Boarding times are random: the algorithm can only plan with their mean and
  must correct its model with the state reports of the cars.

So we use a greedy online rule with an exact model of the cars (method in
[04_allocation_algorithm.md](04_allocation_algorithm.md)).

## Model simplifications (stated explicitly)

* **The algorithm's model of the cars is rebuilt from reports.** The contract's
  `ElevatorState` gives the last floor passed and the stop queue, but no speed
  and no door state. When a report disagrees with the algorithm's model
  ("twin"), the twin keeps moving if it was moving towards the first reported
  stop, or lets its doors finish if they are working on the reported floor.
  Otherwise, it is put at rest on the reported floor. In the main scenario,
  that last case happened 26 times in 2080 reports. We measure the cost of
  this approximation with an "oracle" that sees the real cars. It costs 1 to 4 %
  of journey time up to twice the normal traffic, and 8 % at 2.5 times
  ([07_results.md](07_results.md)).
* **Passenger weight.** Fixed 75 kg per passenger for the weight limit
  (`passenger_weight_kg` in `config/run.json` for the simulator; the
  algorithm, which only receives contract data, also assumes 75 kg).
* **Distance in floors.** Positions and speeds are in floors (contract); floor
  numbers are taken as equally spaced, even where a building lists only some
  floors.
* **No parking strategy**: an idle car waits where it stopped (no return to
  the lobby before a peak).
* **Boarding time** is one draw per passenger (the same value for getting on and
  off, as the contract says), independent of crowding.
