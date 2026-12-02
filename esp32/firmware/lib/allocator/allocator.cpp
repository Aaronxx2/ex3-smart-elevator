#include "allocator.h"

#include <sstream>

namespace elev {
namespace {

int onboardCount(const Car& c) {
    int n = 0;
    for (const Passenger& p : c.passengers) n += p.onboard ? 1 : 0;
    return n;
}

bool needsStop(const Car& c) {
    bool hasRoom = onboardCount(c) < c.capacity;
    for (const Passenger& p : c.passengers) {
        if (p.onboard && p.dst == c.floor) return true;
    }
    if (!hasRoom) return false;
    for (const Passenger& p : c.passengers) {
        if (!p.onboard && p.src == c.floor) return true;
    }
    return false;
}

int chooseDirection(const Car& c) {
    bool above = false, below = false;
    int nearestUp = 1 << 30, nearestDown = 1 << 30;
    for (const Passenger& p : c.passengers) {
        int target = p.onboard ? p.dst : p.src;
        if (target > c.floor) {
            above = true;
            if (target - c.floor < nearestUp) nearestUp = target - c.floor;
        } else if (target < c.floor) {
            below = true;
            if (c.floor - target < nearestDown) nearestDown = c.floor - target;
        }
    }
    if (c.dir == 1 && above) return 1;
    if (c.dir == -1 && below) return -1;
    if (!above && !below) return 0;
    if (above && !below) return 1;
    if (below && !above) return -1;
    return nearestUp <= nearestDown ? 1 : -1;
}

// Doors open at the current floor: everybody for this floor gets out, then the
// assigned people waiting here get in (by id) while there is room.
// Returns how many passengers got out.
int exchange(Car& c, const Params& p) {
    int alighted = 0;
    std::vector<Passenger> kept;
    kept.reserve(c.passengers.size());
    for (const Passenger& q : c.passengers) {
        if (q.onboard && q.dst == c.floor) {
            ++alighted;
        } else {
            kept.push_back(q);
        }
    }
    c.passengers.swap(kept);
    int load = onboardCount(c);
    for (Passenger& q : c.passengers) {
        if (!q.onboard && q.src == c.floor && load < c.capacity) {
            q.onboard = true;
            ++load;
        }
    }
    c.door_left = p.stop_time;
    return alighted;
}

void depart(Car& c, const Params& p) {
    c.dir = chooseDirection(c);
    if (c.dir != 0) c.moving_left = p.floor_travel_time;
}

// One tick - mirror of Elevator.step() in model.py. Returns #passengers dropped.
int step(Car& c, const Params& p) {
    if (c.door_left > 0) {
        --c.door_left;
        return 0;
    }
    if (c.moving_left > 0) {
        --c.moving_left;
        if (c.moving_left > 0) return 0;
        c.floor += c.dir;
        if (needsStop(c)) return exchange(c, p);
        depart(c, p);
        return 0;
    }
    if (needsStop(c)) return exchange(c, p);
    depart(c, p);
    return 0;
}

}  // namespace

int64_t predictAlightSum(Car c, const Params& p) {
    int64_t remaining = (int64_t)c.passengers.size();
    int64_t total = 0;
    int64_t t = 0;
    while (remaining > 0) {
        if (t > p.max_ticks) return INFEASIBLE;
        if (c.door_left > 0) {
            t += c.door_left;
            c.door_left = 0;
            continue;
        }
        if (c.moving_left > 1) {
            t += c.moving_left - 1;
            c.moving_left = 1;
            continue;
        }
        int out = step(c, p);
        total += t * out;
        remaining -= out;
        ++t;
    }
    return total;
}

int64_t marginalCost(const Car& car, const Request& r, const Params& p) {
    int64_t base = predictAlightSum(car, p);
    Car with = car;
    with.passengers.push_back(Passenger{r.id, r.src, r.dst, false});
    int64_t withNew = predictAlightSum(with, p);
    if (base >= INFEASIBLE || withNew >= INFEASIBLE) return INFEASIBLE;
    return withNew - base;
}

Decision allocate(const std::vector<Car>& cars, const Request& r, const Params& p) {
    Decision best{-1, INFEASIBLE + 1};
    for (const Car& c : cars) {
        int64_t cost = marginalCost(c, r, p);
        if (cost < best.cost) best = Decision{c.id, cost};
    }
    return best;
}

namespace {

bool inRange(int64_t v, int64_t lo, int64_t hi) { return v >= lo && v <= hi; }

bool validTrip(int32_t src, int32_t dst) {
    return inRange(src, 0, MAX_FLOOR) && inRange(dst, 0, MAX_FLOOR) && src != dst;
}

}  // namespace

std::string handleLine(const std::string& line, const char* firmwareId) {
    if (line.size() > MAX_LINE) return "ERR line too long";
    std::istringstream in(line);
    std::string cmd;
    if (!(in >> cmd)) return "ERR empty";
    if (cmd == "PING") return std::string("PONG ") + firmwareId;
    if (cmd != "ALLOC") return "ERR unknown command " + cmd;

    Request r{};
    Params p{};
    int32_t n = 0;
    if (!(in >> r.id >> r.src >> r.dst >> p.floor_travel_time >> p.stop_time >> p.max_ticks >> n)) {
        return "ERR bad header";
    }
    if (!validTrip(r.src, r.dst)) return "ERR bad request floors";
    if (!inRange(p.floor_travel_time, 1, MAX_PHASE_TICKS)) return "ERR floor_travel_time out of range";
    if (!inRange(p.stop_time, 0, MAX_PHASE_TICKS)) return "ERR stop_time out of range";
    if (!inRange(p.max_ticks, 1, MAX_TICKS)) return "ERR max_ticks out of range";
    if (!inRange(n, 1, MAX_CARS)) return "ERR car count out of range";

    std::vector<Car> cars(n);
    int32_t totalPassengers = 0;
    for (size_t k = 0; k < cars.size(); ++k) {
        Car& c = cars[k];
        int32_t np = 0;
        if (!(in >> c.id >> c.floor >> c.dir >> c.moving_left >> c.door_left >> c.capacity >> np)) {
            return "ERR bad car";
        }
        for (size_t j = 0; j < k; ++j) {
            if (cars[j].id == c.id) return "ERR duplicate car id";
        }
        if (!inRange(c.floor, 0, MAX_FLOOR) || !inRange(c.dir, -1, 1) ||
            !inRange(c.moving_left, 0, p.floor_travel_time) || !inRange(c.door_left, 0, p.stop_time) ||
            !inRange(c.capacity, 1, MAX_CAPACITY) || (c.moving_left > 0 && c.dir == 0) ||
            (c.moving_left > 0 && c.door_left > 0)) {
            return "ERR car state out of range";
        }
        if (np < 0 || np > MAX_PASSENGERS - totalPassengers) return "ERR too many passengers";
        totalPassengers += np;
        c.passengers.resize(np);
        int32_t onboard = 0;
        for (Passenger& q : c.passengers) {
            int flag = 0;
            if (!(in >> q.id >> q.src >> q.dst >> flag)) return "ERR bad passenger";
            if (!validTrip(q.src, q.dst) || (flag != 0 && flag != 1)) return "ERR passenger out of range";
            q.onboard = flag == 1;
            onboard += flag;
        }
        if (onboard > c.capacity) return "ERR car over capacity";
    }
    std::string extra;
    if (in >> extra) return "ERR trailing data";
    Decision d = allocate(cars, r, p);
    std::ostringstream out;
    out << "ASSIGN " << r.id << ' ' << d.elevator << ' ' << d.cost;
    return out.str();
}

}  // namespace elev
