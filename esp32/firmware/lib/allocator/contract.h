// The shared class contract (contract/CONTRACT.md) on the ESP32 side:
// strict parsing of SimulationConfig, ElevatorState and Request.
// Mirror of elevator_sim/contract.py (same keys, types, bounds and rules).
#pragma once

#include <cstdint>
#include <string>
#include <vector>

#include "json.h"

namespace elev {

const int MAX_FLOOR_ABS = 1000;
const size_t MAX_ELEVATORS = 16;

struct Boarding {
    double mean = 0, stdev = 0, min = 0;
};

struct ElevatorSpec {
    std::string id;
    std::vector<int> floors;  // sorted, unique
    int initialFloor = 0;
    double maxWeightKg = 0;
    int maxPersons = 0;
    double doorOpenS = 0, doorCloseS = 0;
    double vmax = 0, acc = 0;
    Boarding boarding;

    bool servesFloor(int f) const;
    bool serves(int src, int dst) const { return servesFloor(src) && servesFloor(dst); }
    int capacity(double passengerWeightKg) const;
};

struct Config {
    int64_t seed = 0;
    std::string name;
    std::vector<int> floors;
    std::vector<ElevatorSpec> elevators;
};

struct RequestMsg {
    std::string id;
    double time = 0;
    int src = 0, dst = 0;
};

struct StateMsg {
    std::string elevatorId;
    double time = 0;
    int floor = 0;
    std::vector<int> queue;
};

bool parseConfig(const Json& j, Config& out, std::string& err);
bool parseRequest(const Json& j, RequestMsg& out, std::string& err);
bool parseState(const Json& j, StateMsg& out, std::string& err);

}  // namespace elev
