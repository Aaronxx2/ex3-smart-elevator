# 5. Simulation parameters (JSON)

Two files, because the contract forbids any key it does not define.

## `config/building.json`: the contract `SimulationConfig`

Exactly the format of [contract/CONTRACT.md](../contract/CONTRACT.md) (sections 3
to 7, schema in [contract/elevator-contract.schema.json](../contract/elevator-contract.schema.json)).
Any other contract file works too, e.g. `--config contract/example.config.json`.

| key | our value | meaning |
|---|---|---|
| `seed` | 42 | seeds the request generator and the boarding-time draws |
| `building.floors` | `{"min": -1, "max": 19}` | 21 floors, one basement |
| `building.metadata.lobby_floor` | 0 | main entrance (up-peak origin, down-peak destination) |
| `E1`, `E2` | all floors, 13 persons / 1000 kg, doors 2.0 s / 2.5 s, 1.0 floor/s, 0.4 floor/s², boarding 1.2 ± 0.3 s (min 0.5) | local cars |
| `E3`, `E4` | floors 0 and 10–19, 20 persons / 1600 kg, doors 1.8 s / 2.2 s, 1.6 floor/s, 0.5 floor/s², boarding 1.0 ± 0.25 s (min 0.4) | express cars for the upper half |

Checked at load time: the schema (types, required keys, no extra key) and the
rules of section 13 (unique ids, elevator floors inside the building, served
initial floor, `max ≥ min`, `min ≤ mean`, lobby inside the building). Every
request is checked against rule 6 and every answer against rule 8.

## `config/run.json`: our run settings (not contract data)

| key | default | meaning |
|---|---|---|
| `traffic.duration_s` | 3600 | length of the generated request list |
| `traffic.periods[]` | 3 periods | `start_s`, `end_s`, `rate_per_minute` (Poisson), `mix` {`up`, `down`, `inter`} |
| `simulation.algorithm` | `eta` | `round_robin`, `nearest`, `nearest_load`, `eta_own`, `eta`, `remote` |
| `simulation.max_drain_s` | 3600 | time allowed after the last call to deliver everybody |
| `simulation.passenger_weight_kg` | 75 | for `max_weight_kg` (the contract has no passenger weight) |
| `simulation.frame_interval_s` | 0.5 | GUI sampling period |
| `esp.host`, `esp.port` | 127.0.0.1, 5000 | ESP32 (or emulator) on WiFi/TCP |
| `esp.transport`, `esp.serial_port`, `esp.baudrate` | `tcp`, "", 115200 | `serial` = the board's USB cable |
| `esp.timeout_s`, `esp.retries`, `esp.retry_interval_s` | 2.0, 2, 5.0 | link robustness |
| `esp.fallback` | true | decide locally when the ESP fails (never in `compare --remote`) |

Traffic profile of the default run (one simulated hour, ~520 calls):

| period | time | calls/min | up / down / inter |
|---|---|---|---|
| morning up-peak | 0–20 min | 10 | 85 / 5 / 10 % |
| mid-day | 20–40 min | 5 | 35 / 35 / 30 % |
| evening down-peak | 40–60 min | 10 | 5 / 85 / 10 % |

`up` = lobby → another floor, `down` = another floor → lobby, `inter` = between
two non-lobby floors. Only trips that some elevator serves are drawn (rule 6).
Both files are parsed strictly: unknown keys and wrong types are errors.
