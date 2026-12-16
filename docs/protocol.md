# PC ⇄ ESP32 protocol

The ESP32 is the **algorithm** of the shared contract; the PC simulator is the
building. They exchange the contract's own JSON messages, one per line
(UTF-8 / ASCII, `\n`), over WiFi (TCP port 5000) or the board's USB serial
port (115200 baud). Each line gets exactly one reply line.

| PC → ESP | ESP → PC |
|---|---|
| `SimulationConfig` (the whole contract config, one line) | `OK` |
| `ElevatorState` | `OK` |
| `Request` | `Response` |
| `PING` | `PONG <firmware id>` |
| `STATS` | `STATS <last_us> <max_us> <requests> <resyncs>` |
| `RESET` | `OK` (forget the building) |
| `SYNC <token>` | `SYNC <token>` (the same line) |
| `WIFI` (board only) | `WIFI <ip> <port> rssi <dBm> up <s> reset <reason>` or `WIFI down ...` |
| anything invalid | `ERR <message>` |

The JSON objects are exactly the contract's: no extra key (the contract forbids
them), so the kind of message is recognised by its keys (`building` → config,
`queue` → state, `request_id` + `src` → request). `OK`, `ERR`, `PING`, `STATS`,
`RESET`, `SYNC` and `WIFI` are transport framing, not contract data.

## A call

```
PC → {"elevator_id":"E1","time_s":36.62,"floor":3,"queue":[5,9],"persons":2,"load_kg":150.0}
ESP ← OK
...  one ElevatorState per car
PC → {"request_id":"R12","time_s":36.62,"src":0,"dst":14}
ESP ← {"request_id":"R12","elevator_id":"E3"}
```

The PC writes all the lines of a call at once and then reads the replies (one
round trip per call). Floats are written with Python's shortest exact
representation, so the ESP parses the very same doubles.

## State on the ESP

The ESP keeps the building and its twin of every car between messages (that
is what the contract's `ElevatorState` is for).

* **Start of a run:** the PC sends `RESET`, then the configuration, so a run
  never inherits the riders of an earlier run. This was a real bug, found on
  the board: a second run of the same building took different decisions.
* **Reconnection during a run:** the PC sends only the configuration. It is the
  same line, so the ESP keeps its state, and a lost WiFi link costs nothing.
* **Serial link:** when the port opens, the PC sends `SYNC <random token>` until
  that same line comes back, and drops everything received before it. A reply
  from an earlier session can never be taken for the answer to a new message
  (found on the board: a late `PONG` was read as the answer to the
  configuration).

Note: on the ESP32-S3, closing the USB serial port resets the board (reset
reason 11, USB); found while testing. After a reboot the ESP has forgotten its riders: the next state reports rebuild
its twins (with phantom riders for the stops it cannot explain).

## Checks and limits

Every message is parsed strictly (types, required keys, no extra key, floors in
[-1000, 1000]); the configuration is checked against rules 1–5 and 7; a request
must have `src ≠ dst` and an elevator serving both floors.

| limit | value | why |
|---|---|---|
| line length | 16 KB | the line is dropped with `ERR line too long` (memory) |
| elevators | 16 | memory |
| riders remembered | 1024 (all cars) | memory; the PC decides locally above it (`over_limit`) |
| prediction horizon | 10⁶ s | a prediction that does not empty the car is infeasible |

## PC side (`RemoteAlgorithm`)

* a failed exchange (timeout, reset, reboot) is retried `retries` times on a new
  connection, re-sending the configuration;
* every `Response` is validated (JSON, keys, request id, an elevator that serves
  both floors); a bad one counts as a failure;
* a local `EtaInsertion` "shadow" receives the same messages and every ESP
  decision; if the ESP still fails, the shadow decides (`fallbacks`) and the
  ESP is retried after `retry_interval_s`; with `fallback: false` the error
  is raised (`compare --remote` always does this);
* calls that would exceed the ESP limits are decided by the shadow and counted
  as `over_limit`.
