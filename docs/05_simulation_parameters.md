# 5. Simulation parameters (JSON)

All parameters are in one file, [`config/simulation.json`](../config/simulation.json).
They are validated when loaded (`SimConfig.validate`, which raises `ConfigError`
with a clear message). The time unit is the **second**, and floors are numbered
from 0.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `name` | string | `"office-tower-morning-to-evening"` | Scenario name (window title, reports) |
| `time_unit` | string | `"second"` | Documentation only; 1 tick = 1 s |
| `building.floors` | int ≥ 2 | 20 | Number of floors `N` (0 … N-1) |
| `building.lobby_floor` | int | 0 | Main entrance, used for up/down-peak traffic |
| `elevators.count` | int ≥ 1 | 4 | Number of cars `K` |
| `elevators.capacity` | int ≥ 1 | 10 | Max people in a car |
| `elevators.floor_travel_time` | int ≥ 1 | 2 | Seconds per floor (≈ 1.5 m/s with 3 m floors) |
| `elevators.stop_time` | int ≥ 0 | 8 | Seconds per stop: doors opening, boarding, closing |
| `elevators.initial_floors` | int[K] | all at lobby | Starting floor of each car |
| `traffic.seed` | int | 42 | Random seed (same seed → same requests) |
| `traffic.duration` | int | 3600 | Length of the generated request list (s) |
| `traffic.periods[]` | list | 3 periods | Piecewise traffic profile, see below |
| `periods[].name` | string | | Label |
| `periods[].start`, `.end` | int | | Interval `[start, end)` in seconds, inside `duration` |
| `periods[].rate_per_minute` | float ≥ 0 | | Mean arrivals per minute (Poisson) |
| `periods[].mix.up` | float ≥ 0 | | Weight of lobby → upper-floor trips |
| `periods[].mix.down` | float ≥ 0 | | Weight of upper-floor → lobby trips |
| `periods[].mix.inter` | float ≥ 0 | | Weight of floor → floor trips (not the lobby) |
| `simulation.allocator` | string | `"eta"` | `eta`, `nearest`, `round_robin` or `remote` |
| `simulation.max_drain_time` | int | 3600 | Time allowed after the last call to deliver everybody |
| `simulation.max_prediction_ticks` | int | 100000 | Safety bound for the ETA predictor |
| `esp.host`, `esp.port` | string, int | `127.0.0.1`, 5000 | Address of the ESP32 / emulator |
| `esp.timeout_s` | float | 2.0 | Socket timeout per request |

The default profile models one compressed office day: a morning up-peak at
10 calls/min (85 % from the lobby), a quieter mixed mid-day at 5/min, and an
evening down-peak at 10/min (85 % to the lobby).
