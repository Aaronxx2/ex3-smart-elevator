// Smart elevator allocator - portable C++ (no Arduino / OS dependency).
//
// This file is compiled twice:
//   * into the ESP32 firmware  (esp32/firmware, PlatformIO / Arduino core)
//   * into the PC emulator     (esp32/emulator, g++)
// It is a line-by-line port of elevator_sim/model.py + predictor.py +
// allocators.EtaInsertionAllocator, so the ESP32 makes exactly the same
// decisions as the Python simulator (checked by tests/test_esp_emulator.py).
#pragma once

#include <cstdint>
#include <string>
#include <vector>

namespace elev {

const int64_t INFEASIBLE = 1000000000000LL;

// Input limits. Every ALLOC is validated against them before any computation,
// so a malformed or hostile message can neither exhaust the ESP32 RAM (~300 KB)
// nor keep the CPU busy for long: the worst case is bounded by MAX_TICKS.
// The Python side (config.py) enforces the same bounds.
const int32_t MAX_CARS = 16;
const int32_t MAX_PASSENGERS = 512;       // total over all cars, per message
const int32_t MAX_FLOOR = 999;
const int32_t MAX_CAPACITY = 255;
const int32_t MAX_PHASE_TICKS = 3600;     // floor_travel_time and stop_time
const int64_t MAX_TICKS = 1000000;        // prediction horizon (max_ticks)
const size_t MAX_LINE = 16384;            // bytes per message, '\n' excluded

struct Passenger {
    int32_t id;
    int32_t src;
    int32_t dst;
    bool onboard;
};

struct Car {
    int32_t id;
    int32_t floor;
    int32_t dir;          // -1, 0, +1
    int32_t moving_left;  // ticks to the next floor (0 = standing on `floor`)
    int32_t door_left;    // ticks until doors are closed (0 = closed)
    int32_t capacity;
    std::vector<Passenger> passengers;  // on-board first, then waiting in FIFO (boarding) order
};

struct Params {
    int32_t floor_travel_time;
    int32_t stop_time;
    int64_t max_ticks;
};

struct Request {
    int32_t id;
    int32_t src;
    int32_t dst;
};

struct Decision {
    int32_t elevator;
    int64_t cost;
};

// Sum of the predicted drop-off ticks of every passenger of `car` (relative to now),
// assuming no new call is added. INFEASIBLE if it does not empty within max_ticks.
int64_t predictAlightSum(Car car, const Params& p);

// Marginal cost of giving `r` to `car` (= new journey + delay caused to others).
int64_t marginalCost(const Car& car, const Request& r, const Params& p);

// Best car (minimum marginal cost, ties -> first in the list).
Decision allocate(const std::vector<Car>& cars, const Request& r, const Params& p);

// Text protocol (see docs/protocol.md). Returns the reply line WITHOUT '\n'.
std::string handleLine(const std::string& line, const char* firmwareId);

}  // namespace elev
