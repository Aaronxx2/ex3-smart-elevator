#include "contract.h"

#include <algorithm>
#include <cmath>

namespace elev {

namespace {

// Each helper sets `err` (if empty) and returns false on the first problem.
struct Check {
    std::string& err;

    bool fail(const std::string& path, const std::string& msg) {
        if (err.empty()) err = path + ": " + msg;
        return false;
    }

    bool keys(const Json& o, const std::string& path, std::initializer_list<const char*> required,
              std::initializer_list<const char*> optional) {
        if (o.type != Json::Object) return fail(path, "expected an object");
        for (const std::string& k : o.keys) {
            bool known = false;
            for (const char* r : required) known = known || k == r;
            for (const char* r : optional) known = known || k == r;
            if (!known) return fail(path, "unknown key '" + k + "' (extra keys are not allowed)");
        }
        for (const char* r : required)
            if (!o.get(r)) return fail(path, std::string("missing required key '") + r + "'");
        return true;
    }

    bool integer(const Json* v, const std::string& path, int64_t& out, int64_t lo, int64_t hi) {
        if (!v || !v->isInteger()) return fail(path, "expected an integer");
        if (v->num < (double)lo || v->num > (double)hi)
            return fail(path, "out of range [" + std::to_string(lo) + ", " + std::to_string(hi) + "]");
        out = (int64_t)v->num;
        return true;
    }

    bool floor(const Json* v, const std::string& path, int& out) {
        int64_t x;
        if (!integer(v, path, x, -MAX_FLOOR_ABS, MAX_FLOOR_ABS)) return false;
        out = (int)x;
        return true;
    }

    // minimum with `exclusive` false: v >= min; true: v > min
    bool number(const Json* v, const std::string& path, double& out, double min, bool exclusive) {
        if (!v || v->type != Json::Number) return fail(path, "expected a number");
        if (exclusive ? !(v->num > min) : !(v->num >= min))
            return fail(path, exclusive ? "must be > minimum" : "must be >= minimum");
        out = v->num;
        return true;
    }

    bool string(const Json* v, const std::string& path, std::string& out, bool nonEmpty) {
        if (!v || v->type != Json::String) return fail(path, "expected a string");
        if (nonEmpty && v->str.empty()) return fail(path, "must not be empty");
        out = v->str;
        return true;
    }

    bool floors(const Json* v, const std::string& path, std::vector<int>& out) {
        out.clear();
        if (v && v->type == Json::Object) {
            if (!keys(*v, path, {"min", "max"}, {})) return false;
            int lo, hi;
            if (!floor(v->get("min"), path + ".min", lo) || !floor(v->get("max"), path + ".max", hi)) return false;
            if (hi < lo) return fail(path, "max must be >= min");                         // rule 4
            for (int f = lo; f <= hi; ++f) out.push_back(f);
            return true;
        }
        if (v && v->type == Json::Array) {
            if (v->items.empty()) return fail(path, "needs at least one floor");
            for (size_t k = 0; k < v->items.size(); ++k) {
                int f;
                if (!floor(&v->items[k], path + "[" + std::to_string(k) + "]", f)) return false;
                out.push_back(f);
            }
            std::sort(out.begin(), out.end());
            if (std::adjacent_find(out.begin(), out.end()) != out.end()) return fail(path, "duplicate floors");
            return true;
        }
        return fail(path, "expected {\"min\", \"max\"} or a list of floors");
    }
};

bool contains(const std::vector<int>& sorted, int f) {
    return std::binary_search(sorted.begin(), sorted.end(), f);
}

}  // namespace

bool ElevatorSpec::servesFloor(int f) const { return contains(floors, f); }

int ElevatorSpec::capacity(double passengerWeightKg) const {
    int byWeight = maxPersons;
    if (passengerWeightKg > 0) byWeight = (int)std::floor(maxWeightKg / passengerWeightKg);
    int c = std::min(maxPersons, byWeight);
    return c < 1 ? 1 : c;
}

bool parseConfig(const Json& j, Config& out, std::string& err) {
    Check c{err};
    out = Config();
    if (!c.keys(j, "config", {"seed", "building"}, {})) return false;
    if (!c.integer(j.get("seed"), "seed", out.seed, -9000000000000000LL, 9000000000000000LL)) return false;
    const Json* b = j.get("building");
    if (!c.keys(*b, "building", {"name", "floors", "elevators"}, {"address", "metadata"})) return false;
    if (!c.string(b->get("name"), "building.name", out.name, true)) return false;
    std::string scratch;
    if (b->get("address") && !c.string(b->get("address"), "building.address", scratch, false)) return false;
    if (!c.floors(b->get("floors"), "building.floors", out.floors)) return false;
    if (const Json* m = b->get("metadata")) {
        if (!c.keys(*m, "building.metadata", {}, {"building_type", "lobby_floor", "occupants", "timezone", "notes"}))
            return false;
        if (const Json* bt = m->get("building_type")) {
            static const char* TYPES[] = {"office", "residential", "hotel", "hospital", "mixed"};
            bool ok = false;
            for (const char* t : TYPES) ok = ok || (bt->type == Json::String && bt->str == t);
            if (!ok) return c.fail("building.metadata.building_type", "unknown building type");
        }
        if (const Json* lf = m->get("lobby_floor")) {
            int lobby;
            if (!c.floor(lf, "building.metadata.lobby_floor", lobby)) return false;
            if (!contains(out.floors, lobby)) return c.fail("building.metadata.lobby_floor", "not a floor of the building");  // rule 7
        }
        int64_t occ;
        if (m->get("occupants") && !c.integer(m->get("occupants"), "building.metadata.occupants", occ, 0, 9000000000000000LL))
            return false;
        if (m->get("timezone") && !c.string(m->get("timezone"), "building.metadata.timezone", scratch, false)) return false;
        if (m->get("notes") && !c.string(m->get("notes"), "building.metadata.notes", scratch, false)) return false;
    }
    const Json* el = b->get("elevators");
    if (el->type != Json::Array || el->items.empty()) return c.fail("building.elevators", "needs at least one elevator");
    if (el->items.size() > MAX_ELEVATORS) return c.fail("building.elevators", "too many elevators");
    for (size_t k = 0; k < el->items.size(); ++k) {
        const Json& e = el->items[k];
        std::string p = "building.elevators[" + std::to_string(k) + "]";
        if (!c.keys(e, p, {"id", "floors", "initial_floor", "max_weight_kg", "max_persons", "door_open_s",
                           "door_close_s", "max_speed_floors_per_s", "acceleration_floors_per_s2", "boarding_time_s"},
                    {}))
            return false;
        ElevatorSpec s;
        int64_t persons;
        const Json* bt = e.get("boarding_time_s");
        if (!c.string(e.get("id"), p + ".id", s.id, true) || !c.floors(e.get("floors"), p + ".floors", s.floors) ||
            !c.floor(e.get("initial_floor"), p + ".initial_floor", s.initialFloor) ||
            !c.number(e.get("max_weight_kg"), p + ".max_weight_kg", s.maxWeightKg, 0, true) ||
            !c.integer(e.get("max_persons"), p + ".max_persons", persons, 1, 100000) ||
            !c.number(e.get("door_open_s"), p + ".door_open_s", s.doorOpenS, 0, false) ||
            !c.number(e.get("door_close_s"), p + ".door_close_s", s.doorCloseS, 0, false) ||
            !c.number(e.get("max_speed_floors_per_s"), p + ".max_speed_floors_per_s", s.vmax, 0, true) ||
            !c.number(e.get("acceleration_floors_per_s2"), p + ".acceleration_floors_per_s2", s.acc, 0, true) ||
            !c.keys(*bt, p + ".boarding_time_s", {"mean", "std", "min"}, {}) ||
            !c.number(bt->get("mean"), p + ".boarding_time_s.mean", s.boarding.mean, 0, true) ||
            !c.number(bt->get("std"), p + ".boarding_time_s.std", s.boarding.stdev, 0, false) ||
            !c.number(bt->get("min"), p + ".boarding_time_s.min", s.boarding.min, 0, false))
            return false;
        s.maxPersons = (int)persons;
        for (const ElevatorSpec& o : out.elevators)
            if (o.id == s.id) return c.fail(p, "duplicate elevator id");                         // rule 1
        for (int f : s.floors)
            if (!contains(out.floors, f)) return c.fail(p, "floors outside the building");      // rule 2
        if (!s.servesFloor(s.initialFloor)) return c.fail(p, "initial_floor not served");      // rule 3
        if (s.boarding.min > s.boarding.mean) return c.fail(p, "boarding_time_s.min > mean");  // rule 5
        out.elevators.push_back(s);
    }
    return true;
}

bool parseRequest(const Json& j, RequestMsg& out, std::string& err) {
    Check c{err};
    return c.keys(j, "Request", {"request_id", "time_s", "src", "dst"}, {}) &&
           c.string(j.get("request_id"), "request_id", out.id, true) &&
           c.number(j.get("time_s"), "time_s", out.time, 0, false) && c.floor(j.get("src"), "src", out.src) &&
           c.floor(j.get("dst"), "dst", out.dst);
}

bool parseState(const Json& j, StateMsg& out, std::string& err) {
    Check c{err};
    if (!c.keys(j, "ElevatorState", {"elevator_id", "time_s", "floor", "queue"}, {"persons", "load_kg"}) ||
        !c.string(j.get("elevator_id"), "elevator_id", out.elevatorId, false) ||
        !c.number(j.get("time_s"), "time_s", out.time, 0, false) || !c.floor(j.get("floor"), "floor", out.floor))
        return false;
    int64_t persons;
    double load;
    if (j.get("persons") && !c.integer(j.get("persons"), "persons", persons, 0, 1000000)) return false;
    if (j.get("load_kg") && !c.number(j.get("load_kg"), "load_kg", load, 0, false)) return false;
    const Json* q = j.get("queue");
    if (q->type != Json::Array) return c.fail("queue", "expected a list of floors");
    if (q->items.size() > (size_t)(2 * MAX_FLOOR_ABS + 1)) return c.fail("queue", "too long");
    out.queue.clear();
    for (size_t k = 0; k < q->items.size(); ++k) {
        int f;
        if (!c.floor(&q->items[k], "queue[" + std::to_string(k) + "]", f)) return false;
        out.queue.push_back(f);
    }
    return true;
}

}  // namespace elev
