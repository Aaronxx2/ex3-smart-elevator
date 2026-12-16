// One elevator car in continuous time: C++ port of elevator_sim/car.py.
//
// Every floating-point expression is written in the same order as the Python
// code, so both produce bit-identical doubles (IEEE-754, no fused
// multiply-add: build with -ffp-contract=off). Keep the two files in step.
#pragma once

#include <limits>
#include <string>
#include <vector>

#include "contract.h"

namespace elev {

const double INF = std::numeric_limits<double>::infinity();
const double HORIZON_S = 1e6;  // a plan that does not empty the car by then is cut (car.py)

enum Phase { IDLE = 0, MOVING = 1, OPENING = 2, OPEN = 3, CLOSING = 4 };

// The Python Rider also carries its request id (used by eta_own and the
// simulator); the ESP only runs eta, which never reads it, so it is left out:
// 16 bytes per rider instead of ~56, which matters with 1000 riders and a
// copy of the car for every prediction.
struct Rider {
    int src;
    int dst;
    double bt;  // boarding (and alighting) time in this car
};

inline int rdir(const Rider& r) { return r.dst > r.src ? 1 : -1; }

struct Profile {
    double vp, t1, t2, t3, d1;
};

Profile profile(double dist, double v0, double a, double vmax);

class Car {
   public:
    const ElevatorSpec* spec;
    int cap;
    double a, vmax;
    bool keepRejected = false;
    int floor;
    int phase = IDLE;
    int dir = 0;
    double tEnd = INF;
    double now = 0.0;
    std::vector<Rider> onboard, waiting;
    double mT0 = 0.0, mX0 = 0.0, mV0 = 0.0;
    int mTarget;
    double mVp = 0.0, mT1 = 0.0, mT2 = 0.0, mT3 = 0.0, mD1 = 0.0;
    double dropSum = 0.0;

    Car(const ElevatorSpec* s, int capacity);

    Car cloneForPrediction() const;
    void sv(double t, double& s, double& v) const;
    double position(double t) const;
    void startMove(double t, double x0, double v0, int target);
    bool nextStop(int f, int d, int& out) const;  // false = nothing to do
    int departDir() const;
    void plan(double t);
    void fire();
    void advance(double t);
    void assign(const Rider& r, double t);
    void retarget(double t, int f);
    int lastFloor(double t) const;
    std::vector<int> queue() const;
};

}  // namespace elev
