# 6. Testing strategy

Run everything with `python -m pytest`. There are 45 tests and they take about 3 s.

The tests form a pyramid: many fast unit tests at the bottom, then a few system
tests, and a hardware-in-the-loop test at the top.

| Level | What is checked | File |
|---|---|---|
| **Configuration** | The default JSON loads; 10 kinds of invalid config are rejected | `test_config.py` |
| **Unit: elevator rules** | Exact tick timing of a trip, pickup-then-deliver, capacity, passing floors without stopping, SCAN order, direction tie-break, continuous position, independent clones | `test_elevator.py` |
| **Unit: predictor** | *Exactness*: freeze random mid-simulation states, stop sending calls, and check that every predicted drop-off time equals the simulated one | `test_predictor_allocators.py` |
| **Unit: allocators** | Marginal cost of an idle car = own journey; the car already on the floor is chosen; same-destination grouping; a full car is avoided; baselines behave as specified | `test_predictor_allocators.py` |
| **Generator** | Reproducible with a seed; valid floors; sorted; rate within ±3σ; up/down-peak mix | `test_generator_io.py` |
| **I/O** | Request CSV round trip; output has one CALL per request, one STOP per stop, the same first columns as the input, and chronological order | `test_generator_io.py` |
| **System invariants** (every allocator) | Everybody delivered; each passenger boards and alights exactly once, at the right floors, in the allocated car; `call ≤ board < alight`; load ≤ capacity in every frame; positions inside the building; metrics consistent | `test_simulator.py` |
| **Edge cases** | Empty request list; invalid request (src == dst); many simultaneous calls; determinism | `test_simulator.py` |
| **Performance regression** | ETA beats both baselines on the default scenario | `test_simulator.py` |
| **Hardware-in-the-loop** | Builds the ESP32 emulator from the *firmware's* C++ sources, runs whole simulations through TCP, and checks **identical decisions** to Python (3 seeds); also PING and malformed messages → `ERR` | `test_esp_emulator.py` |

## Not automated, checked by hand

* The GUI: run `python -m elevator_sim gui` and check the animation against the
  CSV (a screenshot is in `docs/img/gui.png`).
* The real ESP32 / Wokwi: `pio run`, then start Wokwi, then
  `python -m elevator_sim ping`, then `compare --remote`. The protocol and the
  allocation code are the ones already covered by the emulator test.
