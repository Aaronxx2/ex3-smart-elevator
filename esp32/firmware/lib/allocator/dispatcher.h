// The allocation algorithm running on the ESP32: C++ port of
// elevator_sim/algorithms.py (TwinAlgorithm + resync + EtaInsertion).
//
// Line protocol (docs/protocol.md): one contract JSON object per line, each line
// gets one reply line. SimulationConfig -> OK, ElevatorState -> OK,
// Request -> Response, PING -> PONG <id>, STATS -> STATS <last_us> <max_us> <n>,
// RESET -> OK, SYNC <token> -> SYNC <token>, any error -> ERR <message>. This file has no Arduino / OS
// dependency: it is compiled into the firmware and into the PC emulator.
#pragma once

#include <cstddef>
#include <cstdint>
#include <string>
#include <vector>

#include "car.h"
#include "contract.h"

namespace elev {

const size_t MAX_LINE = 16384;          // bytes per line, newline excluded
const size_t MAX_RIDERS = 1024;         // riders remembered, all cars together
const double PASSENGER_WEIGHT_KG = 75.0;
const double PREDICT_HORIZON_S = HORIZON_S;
const double INFEASIBLE = 1e18;

typedef uint64_t (*ClockUs)();

class Dispatcher {
   public:
    // Handles one line (without its newline); returns the reply (without newline).
    std::string handleLine(const std::string& line, const char* firmwareId, ClockUs clock);

    bool configured() const { return configured_; }
    uint32_t lastUs() const { return lastUs_; }

   private:
    bool configured_ = false;
    std::string configLine_;
    Config cfg_;
    std::vector<Car> cars_;
    uint32_t lastUs_ = 0, maxUs_ = 0, requests_ = 0, resyncs_ = 0;

    std::string handle(const std::string& line, const char* firmwareId, ClockUs clock);
    std::string onConfig(const Json& j, const std::string& line);
    std::string onState(const StateMsg& s);
    std::string onRequest(const RequestMsg& r);
    Car* car(const std::string& id);
    size_t riders() const;
    double cost(const Car& c, const RequestMsg& r) const;
};

}  // namespace elev
