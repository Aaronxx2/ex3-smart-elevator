# PC ⇄ ESP32 protocol

Transport: TCP over WiFi, ESP32 port **5000**. Messages are ASCII, one message
per line (`\n`), and fields are separated by spaces. The PC sends a request and
the ESP32 answers with exactly one line.

| PC → ESP | ESP → PC |
|---|---|
| `PING` | `PONG <firmware-id>` |
| `ALLOC …` (below) | `ASSIGN <rid> <elevator> <cost> <compute_us>` |
| anything invalid | `ERR <reason>` |

```
ALLOC <rid> <src> <dst> <floor_travel_time> <stop_time> <max_ticks> <n_cars>
      repeated n_cars times:
        <car_id> <floor> <dir> <moving_left> <door_left> <capacity> <n_pass>
        repeated n_pass times (on-board first, then waiting in call order):
          <pid> <src> <dst> <onboard 0|1>
```

Example: request 9 (floor 4 → lobby) with one car at floor 3 carrying
passenger 2 (→ 9) and with passenger 5 waiting at 3 (→ 7):

```
PC : ALLOC 9 4 0 2 8 100000 1 1 3 0 0 0 4 2 2 0 9 1 5 3 7 0
ESP: ASSIGN 9 1 84 105      (car 1, marginal cost 84 s, computed in 105 µs)
```

The order of the waiting passengers is their boarding order (FIFO). It must
not be re-sorted by id, because ids need not follow the call order.

### Limits (checked before any computation)

| Field | Allowed |
|---|---|
| line length | ≤ 16384 bytes (a longer line is discarded → `ERR line too long`) |
| `n_cars` | 1–16, with distinct ids |
| passengers per message | ≤ 512 in total, and on board ≤ capacity |
| floors (request, car, passengers) | 0–999, `src ≠ dst` |
| `floor_travel_time` | 1–3600 |
| `stop_time` | 0–3600 |
| `max_ticks` | 1–1 000 000 |
| `dir` | -1, 0, 1; non-zero if `moving_left > 0` |
| `moving_left` | 0–`floor_travel_time` |
| `door_left` | 0–`stop_time`, and not both moving and doors open |
| `capacity` | 1–255 |

Any violation, or trailing data after the last field, gets an `ERR <reason>`
reply, and the connection stays usable. Blank lines are ignored (keep-alive).

The PC checks the two traffic-dependent limits (people in the building, line
length) *before* sending (`protocol.check_limits`). A call over the limit is
decided locally and counted as `over_limit`, rather than being sent and
rejected. The static limits are guaranteed by the config validation.

## Why stateless?

The ESP32 keeps no state between messages. Each `ALLOC` is self-contained, so:
* a reboot, a lost packet or a reconnection can never desynchronise the PC and
  the ESP32. The PC can simply resend the same line on a new connection, and
  `RemoteAllocator` does exactly that (retries, then a local fallback; see
  [02_high_level_design.md](02_high_level_design.md));
* the same firmware works for any building size (no configuration step);
* testing is trivial: the same line always gives the same answer.

The cost is the message size: about 20 bytes per car plus 8 per passenger,
which is well under 1 KB in practice and negligible on WiFi.
