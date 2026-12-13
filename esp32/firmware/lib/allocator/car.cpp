#include "car.h"

#include <algorithm>
#include <cmath>
#include <cstdlib>

namespace elev {

Profile profile(double dist, double v0, double a, double vmax) {
    Profile p;
    double vp = std::sqrt(a * dist + v0 * v0 / 2.0);
    if (vp <= vmax) {
        double t1 = (vp - v0) / a;
        if (t1 < 0.0) t1 = 0.0;
        p.vp = vp;
        p.t1 = t1;
        p.t2 = 0.0;
        p.t3 = vp / a;
        p.d1 = (vp * vp - v0 * v0) / (2.0 * a);
    } else {
        p.vp = vmax;
        p.t1 = (vmax - v0) / a;
        p.d1 = (vmax * vmax - v0 * v0) / (2.0 * a);
        double d3 = vmax * vmax / (2.0 * a);
        p.t2 = (dist - p.d1 - d3) / vmax;
        p.t3 = vmax / a;
    }
    return p;
}

static bool has(const std::vector<int>& v, int x) { return std::find(v.begin(), v.end(), x) != v.end(); }

static void addUnique(std::vector<int>& v, int x) {
    if (!has(v, x)) v.push_back(x);
}

std::vector<int> scanOrder(std::vector<int> stops, int ref, int d) {
    std::vector<int> out;
    auto it = std::find(stops.begin(), stops.end(), ref);
    if (it != stops.end()) {
        out.push_back(ref);
        stops.erase(it);
    }
    if (stops.empty()) return out;
    if (d == 0) {
        int nearS = stops[0];
        for (int s : stops) {
            int ds = std::abs(s - ref), dn = std::abs(nearS - ref);
            if (ds < dn || (ds == dn && s > nearS)) nearS = s;
        }
        d = nearS > ref ? 1 : -1;
    }
    std::vector<int> ahead, behind;
    for (int s : stops) {
        if ((s - ref) * d > 0) ahead.push_back(s);
        else if ((s - ref) * d < 0) behind.push_back(s);
    }
    auto byDist = [ref](int x, int y) { return std::abs(x - ref) < std::abs(y - ref); };
    std::sort(ahead.begin(), ahead.end(), byDist);
    std::sort(behind.begin(), behind.end(), byDist);
    out.insert(out.end(), ahead.begin(), ahead.end());
    out.insert(out.end(), behind.begin(), behind.end());
    return out;
}

Car::Car(const ElevatorSpec* s, int capacity)
    : spec(s), cap(capacity), a(s->acc), vmax(s->vmax), floor(s->initialFloor), mTarget(s->initialFloor) {}

Car Car::cloneForPrediction() const {
    Car c = *this;
    c.keepRejected = true;
    c.dropSum = 0.0;
    return c;
}

void Car::sv(double t, double& s, double& v) const {
    double tau = t - mT0;
    if (tau <= mT1) {
        s = mV0 * tau + a * tau * tau / 2.0;
        v = mV0 + a * tau;
        return;
    }
    tau = tau - mT1;
    if (tau <= mT2) {
        s = mD1 + mVp * tau;
        v = mVp;
        return;
    }
    tau = tau - mT2;
    if (tau > mT3) tau = mT3;
    s = mD1 + mVp * mT2 + mVp * tau - a * tau * tau / 2.0;
    v = mVp - a * tau;
}

double Car::position(double t) const {
    if (phase != MOVING) return (double)floor;
    double s, v;
    sv(t, s, v);
    double dist = std::fabs((double)mTarget - mX0);
    if (s > dist) s = dist;
    return mX0 + dir * s;
}

void Car::startMove(double t, double x0, double v0, int target) {
    phase = MOVING;
    dir = (double)target > x0 ? 1 : -1;
    mT0 = t;
    mX0 = x0;
    mV0 = v0;
    mTarget = target;
    Profile p = profile(std::fabs((double)target - x0), v0, a, vmax);
    mVp = p.vp;
    mT1 = p.t1;
    mT2 = p.t2;
    mT3 = p.t3;
    mD1 = p.d1;
    tEnd = t + (mT1 + mT2 + mT3);
}

std::vector<int> Car::stopSet() const {
    std::vector<int> s;
    for (const Rider& r : onboard) addUnique(s, r.dst);
    if ((int)onboard.size() < cap)
        for (const Rider& r : waiting) addUnique(s, r.src);
    std::sort(s.begin(), s.end());
    return s;
}

void Car::plan(double t) {
    std::vector<int> stops = stopSet();
    if (stops.empty()) {
        phase = IDLE;
        dir = 0;
        tEnd = INF;
        return;
    }
    int f = floor;
    if (has(stops, f)) {
        phase = OPENING;
        tEnd = t + spec->doorOpenS;
        return;
    }
    bool found = false;
    int target = 0;
    if (dir != 0) {
        for (int s : stops) {
            if ((s - f) * dir > 0 && (!found || std::abs(s - f) < std::abs(target - f))) {
                target = s;
                found = true;
            }
        }
    }
    if (!found) {
        for (int s : stops) {
            if (!found || std::abs(s - f) < std::abs(target - f) ||
                (std::abs(s - f) == std::abs(target - f) && s > target)) {
                target = s;
                found = true;
            }
        }
    }
    startMove(t, (double)f, 0.0, target);
}

void Car::fire() {
    double t = tEnd;
    now = t;
    if (phase == MOVING) {
        floor = mTarget;
        phase = OPENING;
        tEnd = t + spec->doorOpenS;
    } else if (phase == OPENING) {
        double busy = 0.0;
        std::vector<Rider> keep;
        for (const Rider& r : onboard) {
            if (r.dst == floor) {
                busy += r.bt;
                dropSum += t;
            } else {
                keep.push_back(r);
            }
        }
        onboard.swap(keep);
        std::vector<Rider> rest;
        for (const Rider& r : waiting) {
            if (r.src == floor && (int)onboard.size() < cap) {
                onboard.push_back(r);
                busy += r.bt;
            } else {
                rest.push_back(r);
            }
        }
        waiting.swap(rest);
        phase = OPEN;
        tEnd = t + busy;
    } else if (phase == OPEN) {
        if (!keepRejected) {
            std::vector<Rider> rest;
            for (const Rider& r : waiting)
                if (r.src != floor) rest.push_back(r);
            waiting.swap(rest);
        }
        phase = CLOSING;
        tEnd = t + spec->doorCloseS;
    } else if (phase == CLOSING) {
        plan(t);
    }
}

void Car::advance(double t) {
    while (tEnd <= t) fire();
    if (t > now) now = t;
}

void Car::assign(const Rider& r, double t) {
    now = t;
    waiting.push_back(r);
    if (phase == IDLE) {
        plan(t);
    } else if (phase == OPEN) {
        if (r.src == floor && (int)onboard.size() < cap) {
            waiting.pop_back();
            onboard.push_back(r);
            tEnd = tEnd + r.bt;
        }
    } else if (phase == MOVING) {
        if ((int)onboard.size() < cap) retarget(t, r.src);
    }
}

void Car::retarget(double t, int f) {
    int d = dir;
    double s, v;
    sv(t, s, v);
    double x = mX0 + d * s;
    if (((double)f - x) * d <= 0 || (mTarget - f) * d <= 0) return;
    if (std::fabs((double)f - x) * 2.0 * a < v * v) return;
    startMove(t, x, v, f);
}

int Car::lastFloor(double t) const {
    if (phase != MOVING) return floor;
    double x = position(t);
    return dir > 0 ? (int)std::floor(x + 1e-9) : (int)std::ceil(x - 1e-9);
}

std::vector<int> Car::queue() const {
    std::vector<int> stops;
    for (const Rider& r : onboard) addUnique(stops, r.dst);
    for (const Rider& r : waiting) addUnique(stops, r.src);
    int ref = floor;
    if (phase == MOVING) {
        ref = mTarget;
        addUnique(stops, ref);
    }
    return scanOrder(stops, ref, dir);
}

}  // namespace elev
