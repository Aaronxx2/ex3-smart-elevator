# 7. Results and conclusion

## Main scenario (`config/simulation.json`, seed 42: 519 calls in one simulated hour)

| Allocator | avg wait (s) | **avg journey (s)** | p95 journey (s) | max journey (s) | stops | floors travelled |
|---|---|---|---|---|---|---|
| round robin | 43.2 | 94.6 | 178 | 254 | 698 | 3922 |
| nearest car | 34.4 | 89.9 | 207 | 375 | 708 | 3404 |
| **ETA insertion** | **24.2** | **64.2** | **121** | **171** | **650** | 3819 |
| ETA on the ESP32 emulator | 24.2 | 64.2 | 121 | 171 | 650 | 3819 |

![comparison](img/comparison.png)

## Sensitivity (5 seeds per scenario: `python scripts/run_experiments.py`)

| Scenario | round robin | nearest car | **ETA** | ETA vs nearest |
|---|---|---|---|---|
| default (4 cars, 10 calls/min at peaks) | 89.4 | 84.4 | **60.6** | −28 % |
| light traffic (×0.5) | 59.4 | 56.0 | **46.8** | −16 % |
| heavy traffic (×1.5) | 128.1 | 141.6 | **77.7** | −45 % |
| 3 cars | 114.6 | 119.8 | **78.9** | −34 % |
| 6 cars | 68.6 | 61.8 | **47.6** | −23 % |

All values are average journey times in seconds (call → arrival).

## Conclusions

1. **ETA insertion reduces the average journey time by 16–45 %** compared with
   the classic nearest-car rule. It also cuts the *tail* (p95 and max journey)
   by 40–60 %, so the gain is not paid for by a few unlucky passengers.
2. **The gain grows with the load.** In light traffic every method finds a
   nearby free car. Under heavy traffic, nearest-car piles calls onto the same
   car, and it even becomes worse than round robin. ETA instead sees the delay
   it would cause to the people already in each car, and spreads and groups
   calls intelligently.
3. **Grouping by destination works.** ETA makes fewer stops (650 vs 708) while
   carrying the same passengers, because people going to the same floor share
   a car. This is the core benefit of destination dispatch.
4. ETA travels a few more floors than nearest-car (3819 vs 3404): it sometimes
   sends a farther car that will deliver everybody faster. If energy matters,
   floors travelled could be added to the cost with a weight.
5. **The method fits a microcontroller.** The C++ port gives *bit-identical*
   decisions (checked by the tests) in about 0.06 ms per call on a PC, and is
   still far below one millisecond on an ESP32. The stateless protocol makes
   the PC ⇄ ESP32 link robust to reboots and message loss.
6. Limitations: the method is greedy and does not forecast future calls.
   Natural next steps are to park idle cars at the lobby before the morning
   peak, to add a fairness/energy weight to the cost, and to learn the traffic
   profile from history ("AI and traffic algorithms").
