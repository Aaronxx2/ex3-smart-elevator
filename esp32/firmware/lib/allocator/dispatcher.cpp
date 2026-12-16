#include "dispatcher.h"

#include <algorithm>
#include <cmath>
#include <new>

#include "json.h"

namespace elev {

namespace {

std::string trim(const std::string& s) {
    size_t b = 0, e = s.size();
    while (b < e && (s[b] == ' ' || s[b] == '\t' || s[b] == '\r' || s[b] == '\n')) ++b;
    while (e > b && (s[e - 1] == ' ' || s[e - 1] == '\t' || s[e - 1] == '\r' || s[e - 1] == '\n')) --e;
    return s.substr(b, e - b);
}

bool in(const std::vector<int>& v, int x) { return std::find(v.begin(), v.end(), x) != v.end(); }

// Sum of drop-off times until the car is empty (algorithms.predict).
double predict(const Car& car, const Rider* extra) {
    Car c = car.cloneForPrediction();
    if (extra) c.assign(*extra, c.now);
    double deadline = c.now + PREDICT_HORIZON_S;
    while (c.tEnd < INF) {
        if (c.tEnd > deadline) return INFEASIBLE;
        c.fire();
    }
    return c.dropSum;
}

// algorithms.resync
void resync(Car& car, const StateMsg& s) {
    double t = s.time;
    const std::vector<int>& q = s.queue;
    std::vector<Rider> onboard, waiting;
    for (const Rider& r : car.onboard)
        if (in(q, r.dst)) onboard.push_back(r);
    for (const Rider& r : car.waiting) {
        if (in(q, r.src)) waiting.push_back(r);
        else if (in(q, r.dst)) onboard.push_back(r);
    }
    std::vector<int> explained;
    for (const Rider& r : onboard) explained.push_back(r.dst);
    for (const Rider& r : waiting) explained.push_back(r.src);
    for (int f : q) {
        if (!in(explained, f)) {
            onboard.push_back(Rider{f, f, car.spec->boarding.mean});  // phantom rider
            explained.push_back(f);
        }
    }
    car.onboard.swap(onboard);
    car.waiting.swap(waiting);
    car.now = t;
    // motion: see algorithms.resync
    if (car.phase == MOVING && !q.empty() && (q[0] - s.floor) * car.dir > 0) {
        double sDone, v;
        car.sv(t, sDone, v);
        double x = (double)s.floor;
        double vb = std::sqrt(2.0 * car.a * std::fabs((double)q[0] - x));
        if (v > vb) v = vb;
        car.floor = s.floor;
        car.startMove(t, x, v, q[0]);
        return;
    }
    if ((car.phase == OPENING || car.phase == OPEN || car.phase == CLOSING) && car.floor == s.floor) return;
    car.floor = s.floor;
    if (!q.empty()) car.dir = q[0] > s.floor ? 1 : (q[0] < s.floor ? -1 : 0);
    else car.dir = 0;
    car.plan(t);
}

}  // namespace

Car* Dispatcher::car(const std::string& id) {
    for (Car& c : cars_)
        if (c.spec->id == id) return &c;
    return nullptr;
}

size_t Dispatcher::riders() const {
    size_t n = 0;
    for (const Car& c : cars_) n += c.onboard.size() + c.waiting.size();
    return n;
}

std::string Dispatcher::onConfig(const Json& j, const std::string& line) {
    if (configured_ && line == configLine_) return "OK";  // same building: keep the state
    Config cfg;
    std::string err;
    if (!parseConfig(j, cfg, err)) return "ERR " + err;
    cfg_ = cfg;
    configLine_ = line;
    cars_.clear();
    for (const ElevatorSpec& s : cfg_.elevators) cars_.emplace_back(&s, s.capacity(PASSENGER_WEIGHT_KG));
    configured_ = true;
    return "OK";
}

std::string Dispatcher::onState(const StateMsg& s) {
    Car* c = car(s.elevatorId);
    if (!c) return "ERR unknown elevator " + s.elevatorId;
    c->advance(s.time);
    std::vector<int> q = c->queue();
    if (q == s.queue && (!s.queue.empty() || c->lastFloor(s.time) == s.floor)) return "OK";
    size_t others = riders() - c->onboard.size() - c->waiting.size();
    if (others + c->onboard.size() + c->waiting.size() + s.queue.size() > MAX_RIDERS) return "ERR too many riders";
    resync(*c, s);
    ++resyncs_;
    return "OK";
}

double Dispatcher::cost(const Car& c, const RequestMsg& r) const {
    double base = predict(c, nullptr);
    Rider extra{r.src, r.dst, c.spec->boarding.mean};
    double withNew = predict(c, &extra);
    if (base >= INFEASIBLE || withNew >= INFEASIBLE) return INFEASIBLE;
    return withNew - base;
}

std::string Dispatcher::onRequest(const RequestMsg& r) {
    if (r.src == r.dst) return "ERR src and dst are equal";
    if (riders() + 1 > MAX_RIDERS) return "ERR too many riders";
    double t = r.time;
    for (Car& c : cars_) c.advance(t);
    Car* best = nullptr;
    double bestCost = 0.0;
    for (Car& c : cars_) {
        if (!c.spec->serves(r.src, r.dst)) continue;
        double k = cost(c, r);
        if (!best || k < bestCost) {
            best = &c;
            bestCost = k;
        }
    }
    if (!best) return "ERR no elevator stops at both floors";
    double t2 = std::max(t, best->now);
    best->advance(t2);
    best->assign(Rider{r.src, r.dst, best->spec->boarding.mean}, t2);
    return "{\"request_id\":" + jsonString(r.id) + ",\"elevator_id\":" + jsonString(best->spec->id) + "}";
}

std::string Dispatcher::handleLine(const std::string& raw, const char* firmwareId, ClockUs clock) {
    // Running out of memory must never crash the board: answer ERR and forget
    // the building (the twin may be half updated). The PC then reconnects and
    // sends the configuration again; its shadow algorithm decides meanwhile.
    try {
        return handle(raw, firmwareId, clock);
    } catch (const std::bad_alloc&) {
        configured_ = false;
        configLine_.clear();
        cars_.clear();
        cars_.shrink_to_fit();
        return "ERR out of memory";
    }
}

std::string Dispatcher::handle(const std::string& raw, const char* firmwareId, ClockUs clock) {
    std::string line = trim(raw);
    if (line == "PING") return std::string("PONG ") + firmwareId;
    if (line == "STATS")
        return "STATS " + std::to_string(lastUs_) + " " + std::to_string(maxUs_) + " " + std::to_string(requests_) +
               " " + std::to_string(resyncs_);
    // SYNC <token> -> SYNC <token>: lets the PC skip replies left over from an
    // earlier session on the serial link (see transport.SerialTransport.open).
    if (line.rfind("SYNC ", 0) == 0 && line.size() <= 64) return line;
    if (line == "RESET") {
        configured_ = false;
        configLine_.clear();
        cars_.clear();
        return "OK";
    }
    if (line.size() > MAX_LINE) return "ERR line too long";
    if (line.empty() || (line[0] != '{' && line[0] != '[')) return "ERR unknown command";
    Json j;
    std::string err;
    if (!parseJson(line, j, err)) return "ERR bad JSON: " + err;
    if (j.type != Json::Object) return "ERR expected a JSON object";
    if (j.get("building") || j.get("seed")) return onConfig(j, line);
    if (!configured_) return "ERR not configured: send the SimulationConfig first";
    if (j.get("queue") || (j.get("elevator_id") && !j.get("request_id"))) {
        StateMsg s;
        if (!parseState(j, s, err)) return "ERR " + err;
        return onState(s);
    }
    if (j.get("request_id")) {
        RequestMsg r;
        if (!parseRequest(j, r, err)) return "ERR " + err;
        uint64_t t0 = clock ? clock() : 0;
        std::string reply = onRequest(r);
        if (clock) {
            lastUs_ = (uint32_t)(clock() - t0);
            if (lastUs_ > maxUs_) maxUs_ = lastUs_;
        }
        ++requests_;
        return reply;
    }
    return "ERR unknown message";
}

}  // namespace elev
