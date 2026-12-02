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
        repeated n_pass times (sorted by id):
          <pid> <src> <dst> <onboard 0|1>
```

Example: request 9 (floor 4 → lobby) with one car at floor 3 carrying
passenger 2 (→ 9) and with passenger 5 waiting at 3 (→ 7):

```
PC : ALLOC 9 4 0 2 8 100000 1 1 3 0 0 0 4 2 2 0 9 1 5 3 7 0
ESP: ASSIGN 9 1 84 105      (car 1, marginal cost 84 s, computed in 105 µs)
```

## Why stateless?

The ESP32 keeps no state between messages. Each `ALLOC` is self-contained, so:
* a reboot, a lost packet or a reconnection can never desynchronise the PC and
  the ESP32;
* the same firmware works for any building size (no configuration step);
* testing is trivial: the same line always gives the same answer.

The cost is the message size: about 20 bytes per car plus 8 per passenger,
which is well under 1 KB in practice and negligible on WiFi.
