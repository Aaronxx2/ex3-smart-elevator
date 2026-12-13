# 7. Results and conclusion

## Algorithms compared

| name | rule |
|---|---|
| `round_robin` | next eligible car in turn |
| `nearest` | eligible car nearest to the caller, with a penalty if it moves away from the caller (textbook nearest car, blind to load) |
| `nearest_load` | `nearest` + the stop time each rider already given to the car will cost (doors + 2 boardings, in floors at full speed) + a penalty if the car is fully booked |
| `eta_own` | earliest predicted arrival of the new passenger (ablation) |
| **`eta`** | smallest increase of the total predicted journey time (ours) |

All five receive only the contract messages and use the same twin with
corrections from the `ElevatorState` reports.

## Main scenario (`config/building.json` + `config/run.json`, seed 42: 520 calls in one hour)

`python -m elevator_sim compare`, times in seconds:

| algorithm | avg wait | avg journey | p95 journey | max journey | stops | floors travelled |
|---|---|---|---|---|---|---|
| round_robin | 29.7 | 63.5 | 148.2 | 236.4 | 755 | 5503 |
| nearest | 21.7 | 53.5 | 139.2 | 191.9 | 764 | 5275 |
| nearest_load | 18.9 | 45.5 | 104.6 | 163.3 | 784 | 5756 |
| eta_own | 14.1 | **37.5** | **71.9** | 135.0 | 774 | 5248 |
| eta | 15.7 | 38.9 | 74.5 | **118.4** | 787 | 5864 |

![comparison](img/comparison.png)

All 520 passengers were delivered, with no re-request (no car was full on
arrival). On this one seed `eta_own` is slightly ahead of `eta` on average.
One seed is not enough to conclude, which is why we ran the experiments below.

## Experiments: 6 scenarios × 10 seeds

`python scripts/run_experiments.py`. Each seed is a new request list and new
boarding times. The full tables are in [experiments.md](experiments.md).

Average journey time (mean ± sd over seeds, in seconds):

| scenario | nearest_load | eta_own | eta | eta vs eta_own | eta vs nearest_load |
|---|---|---|---|---|---|
| office tower, light (x0.5) | 32.1 ± 0.3 | 28.9 ± 0.5 | **28.2 ± 0.5** | −2 % | −12 % |
| office tower, default (x1) | 43.7 ± 2.8 | 36.5 ± 1.6 | **35.6 ± 1.8** | −3 % | −19 % |
| office tower, busy (x1.5) | 61.8 ± 3.1 | 49.3 ± 2.3 | **47.1 ± 1.1** | −4 % | −24 % |
| office tower, heavy (x2) | 84.2 ± 5.4 | 68.0 ± 5.5 | **61.1 ± 3.9** | −10 % | −27 % |
| office tower, overload (x2.5) | 116.8 ± 13.1 | 96.7 ± 14.3 | **78.5 ± 8.2** | −19 % | −33 % |
| contract example (2 cars), x0.5 | 61.0 ± 3.8 | 55.2 ± 3.6 | **55.0 ± 3.8** | −0 % | −10 % |

Passengers who had to call again because their car was full, summed over the 10 seeds:

| scenario | round_robin | nearest | nearest_load | eta_own | eta |
|---|---|---|---|---|---|
| heavy (x2) | 3171 | 6858 | 318 | 124 | **24** |
| overload (x2.5) | 10020 | 19142 | 2548 | 1654 | **770** |

## ESP32

* **Same decisions.** The C++ port gives the same output file as Python, row
  for row:
  * on the PC emulator, on 3 buildings (automated test);
  * on the real ESP32-S3, on the 520 calls of the main scenario (`output/esp32_s3/`).
* **Compute time.** Measured on the board, with every answer also checked
  against Python (full table in [esp32_measurements.md](esp32_measurements.md)):
  * about 8 ms per call for 4 cars with 20 riders;
  * it grows with the number of riders already assigned: 57 ms with 160 riders,
    0.93 s in the worst case the limits allow (1000 riders on one car).
* **Main scenario over USB.** About 12 ms per call: 4 states plus the request,
  round trip included.
* **Main scenario over WiFi** (the assignment's link): output identical to
  Python too (`output/esp32_s3_wifi/`), about 40 ms per call with a very weak
  signal. In one of 4 runs the board lost the network; the PC's local copy of
  the algorithm took over and the result was unchanged.

## Conclusions

1. **The objective matters more than the distance.** The two predictive
   algorithms beat the distance-based ones in every scenario. At default
   traffic, `eta` is 19 % better than `nearest_load` and 38 % better than
   round robin on average journey time, and the 95th percentile drops from
   93 s to 66 s.
2. **Counting the delay to others pays off under load.** At light traffic
   `eta` and `eta_own` are within 3 %, because one more stop costs almost
   nothing. As traffic grows, a stop added to a busy car delays many riders.
   `eta` avoids that: it is 10 % better at x2 and 19 % better at x2.5, with
   about 5 times fewer full-car re-requests at x2 (24 vs 124 over 10 seeds),
   and a much lower 95th percentile. This term is what we add to a plain ETA
   rule.
3. **Robust, not just fast.** `nearest` collapses under load: it piles people
   into the nearest car, which then turns them away. Its average is 3.4 times
   that of `eta` at x2. `eta` degrades smoothly.
4. **A contract-only algorithm works.** The algorithm never reads the
   simulator's memory. It keeps a twin of each car and corrects it with the
   `ElevatorState` reports (about 127 corrections in the main run, due to random
   boarding times). With deterministic boarding the twin needs no correction
   at all, which shows that the model is exact.
5. **It fits on a microcontroller.** The same algorithm runs on an ESP32-S3,
   gives the same decisions bit for bit, and answers in a few milliseconds
   for realistic loads.

## Threats to validity

* One building (plus the contract example), one synthetic traffic model
  (Poisson, three periods), 10 seeds per scenario.
* The car rules are ours (SCAN, direction-agnostic boarding, no parking
  strategy); other rules would change all the numbers, not only ours.
* The 75 kg passenger weight is an assumption: the contract gives no weight.
* The baselines also benefit from the twin and its corrections; a simpler
  baseline without any model would look worse.
* After an ESP reboot, riders it forgot become "phantoms" rebuilt from the car
  reports. The state is then approximate until the cars empty (tested: everybody
  is still delivered).
