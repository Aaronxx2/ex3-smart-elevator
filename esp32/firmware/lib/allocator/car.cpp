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

// car.py _nearer: the stop nearer to f (ties: the upper one)
static void nearer(bool& found, int& best, int s, int f) {
    if (!found || std::abs(s - f) < std::abs(best - f) || (std::abs(s - f) == std::abs(best - f) && s > best)) {
        best = s;
        found = true;
    }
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

bool Car::nextStop(int f, int d, int& out) const {
    bool room = (int)onboard.size() < cap;
    bool found = false;
    int best = 0;
    if (d == 0) {
        for (const Rider& r : onboard) nearer(found, best, r.dst, f);
        if (room)
            for (const Rider& r : waiting) nearer(found, best, r.src, f);
        out = best;
        return found;
    }
    const int dirs[2] = {d, -d};
    for (int e : dirs) {
        found = false;
        for (const Rider& r : onboard)
            if ((r.dst - f) * e >= 0) nearer(found, best, r.dst, f);
        if (room)
            for (const Rider& r : waiting)
                if ((r.src - f) * e >= 0 && rdir(r) == e) nearer(found, best, r.src, f);
        if (found) {
            out = best;
            return true;
        }
        bool hasFar = false;
        int far = 0;
        if (room)
            for (const Rider& r : waiting)
                if ((r.src - f) * e > 0 && (!hasFar || std::abs(r.src - f) > std::abs(far - f))) {
                    far = r.src;
                    hasFar = true;
                }
        if (hasFar) {
            out = far;
            return true;
        }
    }
    return false;
}

int Car::departDir() const {
    int f = floor, d = dir;
    if (d != 0) {
        bool room = (int)onboard.size() < cap;
        for (const Rider& r : onboard)
            if ((r.dst - f) * d > 0) return d;
        for (const Rider& r : waiting)
            if ((r.src == f && rdir(r) == d) || (room && (r.src - f) * d > 0)) return d;
    }
    for (const Rider& r : waiting)
        if (r.src == f) return rdir(r);
    return (!onboard.empty() || !waiting.empty()) ? -d : 0;
}

void Car::plan(double t) {
    int f = floor;
    int target;
    if (!nextStop(f, dir, target)) {
        phase = IDLE;
        dir = 0;
        tEnd = INF;
    } else if (target == f) {
        phase = OPENING;
        tEnd = t + spec->doorOpenS;
    } else {
        startMove(t, (double)f, 0.0, target);
    }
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
        dir = departDir();
        std::vector<Rider> rest;
        for (const Rider& r : waiting) {
            if (r.src == floor && rdir(r) == dir && (int)onboard.size() < cap) {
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
                if (!(r.src == floor && rdir(r) == dir)) rest.push_back(r);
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
        if (r.src == floor && (int)onboard.size() < cap && (dir == 0 || rdir(r) == dir)) {
            waiting.pop_back();
            onboard.push_back(r);
            dir = rdir(r);
            tEnd = tEnd + r.bt;
        }
    } else if (phase == MOVING) {
        if ((int)onboard.size() < cap && rdir(r) == dir) retarget(t, r.src);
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

// car.py queue(): floors where the doors will open, in order, if no new rider comes.
std::vector<int> Car::queue() const {
    Car c = cloneForPrediction();
    std::vector<int> out;
    if (c.phase == OPENING) out.push_back(c.floor);
    double deadline = c.now + HORIZON_S;
    while (c.tEnd < INF && c.tEnd <= deadline) {
        c.fire();
        if (c.phase == OPENING && (out.empty() || out.back() != c.floor)) out.push_back(c.floor);
    }
    return out;
}

}  // namespace elev
