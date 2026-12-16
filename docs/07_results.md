# 7. Results and conclusion

## Algorithms compared

| name | rule |
|---|---|
| `round_robin` | next eligible car in turn |
| `nearest` | eligible car nearest to the caller, with a penalty if it moves away from the caller (textbook nearest car, blind to load) |
| `nearest_load` | `nearest` + the stop time each rider already given to the car will cost (doors + 2 boardings, in floors at full speed) + a penalty if the car is fully booked |
| `eta_own` | earliest predicted arrival of the new passenger (ablation) |
| **`eta`** | smallest increase of the total predicted journey time (ours) |
| `eta_oracle` | reference only, not a contract algorithm: the `eta` cost computed on the simulator's real cars instead of the twin |

The five contract algorithms receive only the contract messages and use the
same twin, corrected by the `ElevatorState` reports.

## Main scenario (`config/building.json` + `config/run.json`, seed 42: 520 calls in one hour)

`python -m elevator_sim compare`, times in seconds:

| algorithm | avg wait | avg journey | p95 journey | max journey | stops | floors travelled |
|---|---|---|---|---|---|---|
| round_robin | 38.4 | 65.5 | 146.7 | 233.3 | 768 | 5564 |
| nearest | 27.2 | 54.6 | 139.5 | 270.0 | 770 | 5139 |
| nearest_load | 23.8 | 47.1 | 110.7 | 180.8 | 816 | 5608 |
| eta_own | 16.8 | 38.2 | 70.0 | 119.3 | 777 | 5202 |
| **eta** | 18.3 | **38.1** | **66.9** | 122.7 | 787 | 5908 |
| *eta_oracle* | *18.1* | *37.8* | *68.3* | *107.5* | | |

![comparison](img/comparison.png)

All 520 passengers were delivered. `nearest` had one re-request, the others
none. On this single seed, `eta` and `eta_own` are equal on average. The
experiments below test whether the differences are significant.

## Experiments: 6 scenarios × 10 seeds

`python scripts/run_experiments.py`. Each seed is a new request list and new
boarding times. The full tables are in [experiments.md](experiments.md).

Average journey time (mean ± sd over seeds, in seconds):

| scenario | nearest_load | eta_own | eta |
|---|---|---|---|
| office tower, light (x0.5) | 32.4 ± 0.8 | 29.0 ± 0.7 | **28.4 ± 0.6** |
| office tower, default (x1) | 43.3 ± 2.0 | 36.6 ± 1.8 | **36.1 ± 1.6** |
| office tower, busy (x1.5) | 59.9 ± 1.7 | 49.5 ± 1.4 | **48.3 ± 1.8** |
| office tower, heavy (x2) | 79.7 ± 5.5 | 67.0 ± 5.5 | **60.9 ± 4.1** |
| office tower, overload (x2.5) | 112.8 ± 13.5 | 99.1 ± 16.2 | **79.3 ± 9.4** |
| contract example (2 cars), x0.5 | 61.9 ± 3.6 | 55.5 ± 3.6 | **55.5 ± 3.7** |

The standard deviations above mostly show how the seeds differ from each
other. Every algorithm faces the same passengers on a given seed, so the
right test is **paired**, seed by seed. Here, difference = `eta` minus the
other algorithm (negative means `eta` is better), wins = seeds where `eta` is
better out of 10, and p = two-sided paired t-test:

| scenario | vs eta_own | vs nearest_load | vs eta_oracle (cost of the twin) |
|---|---|---|---|
| light (x0.5) | −0.64 s, 9/10, p = 0.002 | −4.0 s, 10/10, p < 0.001 | +0.16 s, p = 0.07 |
| default (x1) | −0.53 s, 9/10, p = 0.058 | −7.2 s, 10/10, p < 0.001 | +0.75 s, p < 0.001 |
| busy (x1.5) | −1.13 s, 7/10, p = 0.074 | −11.6 s, 10/10, p < 0.001 | +1.78 s, p < 0.001 |
| heavy (x2) | −6.05 s, 10/10, p < 0.001 | −18.8 s, 10/10, p < 0.001 | +1.75 s, p = 0.003 |
| overload (x2.5) | −19.8 s, 10/10, p < 0.001 | −33.5 s, 10/10, p < 0.001 | +5.92 s, p = 0.003 |
| contract example | +0.01 s, 5/10, p = 0.98 | −6.4 s, 10/10, p < 0.001 | −0.00 s, p = 0.99 |

95th percentile of journey time:

| scenario | nearest_load | eta_own | eta |
|---|---|---|---|
| default (x1) | 92.4 ± 8.3 | 71.2 ± 6.0 | **67.1 ± 5.5** |
| heavy (x2) | 175.2 ± 13.9 | 146.7 ± 18.7 | **119.5 ± 10.5** |
| overload (x2.5) | 283.1 ± 75.7 | 265.6 ± 89.6 | **173.7 ± 40.0** |

Passengers who had to call again because their car was full, summed over the 10 seeds:

| scenario | round_robin | nearest | nearest_load | eta_own | eta |
|---|---|---|---|---|---|
| heavy (x2) | 2349 | 6465 | 112 | 63 | **20** |
| overload (x2.5) | 6905 | 18912 | 1256 | 1013 | **378** |

## ESP32

* **Same decisions.** The C++ port gives the same output file as Python, row
  for row:
  * on the PC emulator, on 3 buildings (automated test);
  * on the real ESP32-S3, for the 520 calls of the main scenario: 2 runs over
    USB and 2 over WiFi, all identical, with 0 fallbacks
    (`output/esp32_s3/`, `output/esp32_s3_wifi/`).
* **Time per call.** One call means 4 state reports plus the request. It takes
  about 12 ms over USB, and 40 to 130 ms over WiFi: the home network has a very
  weak signal and its latency varies from day to day.
* **Compute time on the board.** It grows with the number of riders already
  assigned; every answer was checked against Python. The figures are in
  [esp32_measurements.md](esp32_measurements.md).

## Conclusions

1. **The objective matters more than the distance.** The two predictive
   algorithms beat the distance-based ones in every scenario. At default
   traffic, `eta` beats `nearest_load` on all 10 seeds by 7.2 s on average
   (−17 %), and the 95th percentile drops from 92 s to 67 s.
2. **Counting the delay to others pays off, more and more with load.** With
   light to busy traffic (x0.5 to x1.5), `eta` is only slightly better than
   `eta_own`: 0.5 to 1.1 s, winning 7 to 9 seeds out of 10. That difference is
   significant at x0.5 and borderline at x1 and x1.5 (p ≈ 0.06 to 0.07). As traffic grows, an extra
   stop on a busy car delays many riders. `eta` avoids that: it is 9 % better
   at x2 and 20 % better at x2.5, on 10 seeds out of 10, with 3 times fewer
   full-car re-requests at x2 (20 vs 63) and a much lower 95th percentile. On
   the contract example (2 cars, light traffic) the two are equal.
3. **Robust, not just fast.** `nearest` collapses under load: it piles people
   into the nearest car, which then turns them away. At x2 its average is
   4.6 times that of `eta`. `eta` degrades smoothly.
4. **A contract-only algorithm works, and we measured its price.** The
   algorithm never reads the simulator's memory. It keeps a twin of each car
   and corrects it with the `ElevatorState` reports. The report has no speed
   and no door state, so the twin is an approximation. Running the same cost
   on the real cars (`eta_oracle`) shows the price: 0.5 to 4 % of journey time
   up to twice the normal traffic, and 8 % at 2.5 times. With deterministic
   boarding the twin needs no correction at all (tested), which shows that its
   model of the cars is exact.
5. **It fits on a microcontroller.** The same algorithm runs on an ESP32-S3,
   gives the same decisions bit for bit, over USB and over WiFi, and answers in
   a few milliseconds for realistic loads.

## Threats to validity

* One building (plus the contract example), one synthetic traffic model
  (Poisson, three periods), 10 seeds per scenario. The p-values are not
  corrected for the 18 comparisons. The conclusions above rely on p < 0.01 or
  on 10/10 wins.
* The car rules are ours (directional SCAN, no parking strategy). Other rules
  would change all the numbers, not only ours.
* The 75 kg passenger weight is an assumption: the contract gives no weight.
* The baselines also benefit from the twin and its corrections. A simpler
  baseline without any model would look worse.
* After an ESP reboot, the riders it forgot become "phantoms" rebuilt from the
  car reports. The state is then approximate until the cars empty. This is
  tested: everybody is still delivered.
