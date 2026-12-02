# 5. Simulation parameters (JSON)

All parameters are in one file, [`config/simulation.json`](../config/simulation.json).
They are validated when loaded (`SimConfig.validate`, which raises `ConfigError`
with a clear message). The time unit is the **second**, and floors are numbered
from 0.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `name` | string | `"office-tower-morning-to-evening"` | Scenario name (window title, reports) |
| `time_unit` | string | `"second"` | Documentation only; 1 tick = 1 s |
| `building.floors` | int in [2, 1000] | 20 | Number of floors `N` (0 … N-1) |
| `building.lobby_floor` | int | 0 | Main entrance, used for up/down-peak traffic |
| `elevators.count` | int in [1, 16] | 4 | Number of cars `K` |
| `elevators.capacity` | int in [1, 255], and `count × capacity ≤ 512` | 10 | Max people in a car |
| `elevators.floor_travel_time` | int in [1, 3600] | 2 | Seconds per floor (≈ 1.5 m/s with 3 m floors) |
| `elevators.stop_time` | int in [0, 3600] | 8 | Seconds the doors stay open at a stop. A stop costs `stop_time + 1` ticks in total |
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
| `simulation.allocator` | string | `"eta"` | `round_robin`, `nearest`, `nearest_load`, `eta_own`, `eta` or `remote` |
| `simulation.max_drain_time` | int ≥ 0 | 3600 | Time allowed after the last call to deliver everybody. Passengers left over are reported as `undelivered` |
| `simulation.max_prediction_ticks` | int, at least `4·floors·(τ_f+τ_s+1)` and at most 10⁶ | 100000 | Safety bound for the ETA predictor |
| `esp.host`, `esp.port` | string, int in [1, 65535] | `127.0.0.1`, 5000 | Address of the ESP32 / emulator |
| `esp.timeout_s` | float > 0 | 2.0 | Socket timeout per exchange |
| `esp.retries` | int in [0, 10] | 2 | Extra attempts, each on a new connection, before giving up on a call |
| `esp.retry_interval_s` | float ≥ 0 | 5.0 | After a failure, decide locally for this long before trying the ESP again |
| `esp.fallback` | bool | true | Decide locally (same algorithm) when the ESP is unreachable or answers badly |

**Validation is strict.** An unknown key (a typo), a wrong JSON type (for
example `"20"` or `20.5` for an integer, or `true` for a number), a missing
required key or an out-of-range value all raise `ConfigError` with the full
path of the key. The upper bounds are the ESP32 message limits, so every
message a valid config produces is *structurally* accepted by the board.
The config cannot bound the *traffic*. If more than 512 people are in the
building at once, a snapshot is too large for one message. `RemoteAllocator`
detects this before sending, decides that call locally, and reports it as
`over_limit`, separately from link failures.

The default profile models one compressed office day: a morning up-peak at
10 calls/min (85 % from the lobby), a quieter mixed mid-day at 5/min, and an
evening down-peak at 10/min (85 % to the lobby).
