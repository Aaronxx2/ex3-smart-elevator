"""Simulation parameters: loading, defaults and validation of the JSON config."""
from __future__ import annotations

import json
import typing
from dataclasses import dataclass, field, fields
from pathlib import Path

from . import protocol

# Static bounds, shared with the ESP32 firmware (protocol.py mirrors allocator.h).
# They guarantee that the *structure* of every message is accepted by the board.
# They cannot bound the *traffic*: how many people are waiting depends on the
# requests, so a snapshot can still exceed protocol.MAX_PASSENGERS at run time.
# RemoteAllocator checks that before sending and decides such calls locally,
# reported separately as "over_limit".
MAX_FLOORS = protocol.MAX_FLOOR + 1
MAX_CARS = protocol.MAX_CARS
MAX_CAPACITY = protocol.MAX_CAPACITY
MAX_PHASE_TICKS = protocol.MAX_PHASE_TICKS
MAX_PREDICTION_TICKS = protocol.MAX_TICKS
ALLOCATOR_CHOICES = ("round_robin", "nearest", "nearest_load", "eta_own", "eta", "remote")


class ConfigError(ValueError):
    """Raised when the simulation JSON is invalid."""


@dataclass
class BuildingConfig:
    floors: int = 20
    lobby_floor: int = 0


@dataclass
class ElevatorsConfig:
    count: int = 4
    capacity: int = 10
    floor_travel_time: int = 2   # seconds to travel one floor
    stop_time: int = 8           # seconds the doors stay open at a stop (open + boarding + close)
    initial_floors: list[int] = field(default_factory=list)


@dataclass
class TrafficMix:
    up: float = 1.0      # lobby -> upper floor
    down: float = 0.0    # upper floor -> lobby
    inter: float = 0.0   # upper floor -> other upper floor

    def normalized(self) -> tuple[float, float, float]:
        total = self.up + self.down + self.inter
        return self.up / total, self.down / total, self.inter / total


@dataclass
class TrafficPeriod:
    start: int
    end: int
    rate_per_minute: float
    mix: TrafficMix
    name: str = ""


@dataclass
class TrafficConfig:
    seed: int = 42
    duration: int = 3600
    periods: list[TrafficPeriod] = field(default_factory=list)


@dataclass
class SimulationSettings:
    allocator: str = "eta"
    max_drain_time: int = 3600          # extra time after the last request to deliver everybody
    max_prediction_ticks: int = 100000  # safety bound for the ETA predictor


@dataclass
class EspConfig:
    host: str = "127.0.0.1"
    port: int = 5000
    timeout_s: float = 2.0
    retries: int = 2                 # extra attempts (new connection each) per call
    retry_interval_s: float = 5.0    # after a failure, decide locally for this long
    fallback: bool = True            # decide locally when the ESP is unreachable
    transport: str = "tcp"           # "tcp" (WiFi) or "serial" (USB cable)
    serial_port: str = ""            # e.g. "COM5" or "/dev/ttyACM0", for transport "serial"
    baudrate: int = 115200


@dataclass
class SimConfig:
    name: str = "default"
    building: BuildingConfig = field(default_factory=BuildingConfig)
    elevators: ElevatorsConfig = field(default_factory=ElevatorsConfig)
    traffic: TrafficConfig = field(default_factory=TrafficConfig)
    simulation: SimulationSettings = field(default_factory=SimulationSettings)
    esp: EspConfig = field(default_factory=EspConfig)

    # ------------------------------------------------------------------ loading
    @staticmethod
    def from_dict(data: dict) -> "SimConfig":
        """Build and validate a config. Every problem (unknown key, wrong type,
        value out of range) raises ConfigError naming the offending key."""
        _expect_dict(data, "<root>")
        _check_keys(data, {"name", "time_unit", "building", "elevators", "traffic", "simulation",
                           "esp"}, "<root>")
        tr = _expect_dict(data.get("traffic", {}), "traffic")
        _check_keys(tr, {"seed", "duration", "periods"}, "traffic")
        periods_raw = tr.get("periods", [])
        if not isinstance(periods_raw, list):
            raise ConfigError("traffic.periods must be a list")
        periods = []
        for i, raw in enumerate(periods_raw):
            where = f"traffic.periods[{i}]"
            _expect_dict(raw, where)
            _check_keys(raw, {"name", "start", "end", "rate_per_minute", "mix"}, where)
            for key in ("start", "end", "rate_per_minute"):
                if key not in raw:
                    raise ConfigError(f"{where}.{key} is required")
            periods.append(TrafficPeriod(
                start=_typed(raw["start"], int, f"{where}.start"),
                end=_typed(raw["end"], int, f"{where}.end"),
                rate_per_minute=_typed(raw["rate_per_minute"], float, f"{where}.rate_per_minute"),
                mix=_build(TrafficMix, raw.get("mix", {}), f"{where}.mix"),
                name=_typed(raw.get("name", ""), str, f"{where}.name"),
            ))
        cfg = SimConfig(
            name=_typed(data.get("name", "default"), str, "name"),
            building=_build(BuildingConfig, data.get("building", {}), "building"),
            elevators=_build(ElevatorsConfig, data.get("elevators", {}), "elevators"),
            traffic=TrafficConfig(
                seed=_typed(tr.get("seed", 42), int, "traffic.seed"),
                duration=_typed(tr.get("duration", 3600), int, "traffic.duration"),
                periods=periods,
            ),
            simulation=_build(SimulationSettings, data.get("simulation", {}), "simulation"),
            esp=_build(EspConfig, data.get("esp", {}), "esp"),
        )
        if not cfg.elevators.initial_floors:
            cfg.elevators.initial_floors = [cfg.building.lobby_floor] * cfg.elevators.count
        cfg.validate()
        return cfg

    @staticmethod
    def load(path: str | Path) -> "SimConfig":
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except FileNotFoundError:
            raise ConfigError(f"config file not found: {path}") from None
        except json.JSONDecodeError as exc:
            raise ConfigError(f"{path} is not valid JSON: {exc}") from None
        return SimConfig.from_dict(data)

    # --------------------------------------------------------------- validation
    def validate(self) -> None:
        b, e, tr, sim, esp = self.building, self.elevators, self.traffic, self.simulation, self.esp
        if not 2 <= b.floors <= MAX_FLOORS:
            raise ConfigError(f"building.floors must be in [2, {MAX_FLOORS}]")
        if not 0 <= b.lobby_floor < b.floors:
            raise ConfigError("building.lobby_floor must be inside the building")
        if not 1 <= e.count <= MAX_CARS:
            raise ConfigError(f"elevators.count must be in [1, {MAX_CARS}]")
        if not 1 <= e.capacity <= MAX_CAPACITY:
            raise ConfigError(f"elevators.capacity must be in [1, {MAX_CAPACITY}]")
        if e.count * e.capacity > protocol.MAX_PASSENGERS:
            raise ConfigError(f"elevators.count x elevators.capacity = {e.count * e.capacity} exceeds "
                              f"{protocol.MAX_PASSENGERS}, the most people the ESP32 accepts per message")
        if not 1 <= e.floor_travel_time <= MAX_PHASE_TICKS:
            raise ConfigError(f"elevators.floor_travel_time must be in [1, {MAX_PHASE_TICKS}]")
        if not 0 <= e.stop_time <= MAX_PHASE_TICKS:
            raise ConfigError(f"elevators.stop_time must be in [0, {MAX_PHASE_TICKS}]")
        if len(e.initial_floors) != e.count:
            raise ConfigError("elevators.initial_floors must have one entry per elevator")
        if any(not 0 <= f < b.floors for f in e.initial_floors):
            raise ConfigError("elevators.initial_floors must be inside the building")
        if tr.duration < 1:
            raise ConfigError("traffic.duration must be >= 1")
        for p in tr.periods:
            if not 0 <= p.start < p.end <= tr.duration:
                raise ConfigError(f"traffic period '{p.name}' must satisfy 0 <= start < end <= duration")
            if p.rate_per_minute < 0:
                raise ConfigError(f"traffic period '{p.name}' has a negative rate")
            if min(p.mix.up, p.mix.down, p.mix.inter) < 0 or p.mix.up + p.mix.down + p.mix.inter <= 0:
                raise ConfigError(f"traffic period '{p.name}' has an invalid mix")
            if b.floors < 3 and p.mix.inter > 0:
                raise ConfigError("inter-floor traffic needs at least 3 floors")
        if sim.allocator not in ALLOCATOR_CHOICES:
            raise ConfigError(f"simulation.allocator must be one of {list(ALLOCATOR_CHOICES)}")
        if sim.max_drain_time < 0:
            raise ConfigError("simulation.max_drain_time must be >= 0")
        # The predictor must be able to see a car empty itself; a tiny horizon
        # silently turns every cost into INFEASIBLE (all calls -> car 0).
        min_horizon = 4 * b.floors * (e.floor_travel_time + e.stop_time + 1)
        if not min(min_horizon, MAX_PREDICTION_TICKS) <= sim.max_prediction_ticks <= MAX_PREDICTION_TICKS:
            raise ConfigError(f"simulation.max_prediction_ticks must be in "
                              f"[{min(min_horizon, MAX_PREDICTION_TICKS)}, {MAX_PREDICTION_TICKS}] "
                              f"for this building")
        if not esp.host:
            raise ConfigError("esp.host must not be empty")
        if not 1 <= esp.port <= 65535:
            raise ConfigError("esp.port must be in [1, 65535]")
        if esp.timeout_s <= 0 or esp.retry_interval_s < 0:
            raise ConfigError("esp.timeout_s must be > 0 and esp.retry_interval_s >= 0")
        if not 0 <= esp.retries <= 10:
            raise ConfigError("esp.retries must be in [0, 10]")
        if esp.transport not in ("tcp", "serial"):
            raise ConfigError('esp.transport must be "tcp" or "serial"')
        if esp.transport == "serial" and not esp.serial_port:
            raise ConfigError('esp.serial_port is required when esp.transport is "serial"')
        if esp.baudrate <= 0:
            raise ConfigError("esp.baudrate must be > 0")


# ---------------------------------------------------------------- helpers
def _expect_dict(value, where: str) -> dict:
    if not isinstance(value, dict):
        raise ConfigError(f"{where} must be a JSON object")
    return value


def _check_keys(data: dict, allowed: set[str], where: str) -> None:
    unknown = sorted(set(data) - allowed)
    if unknown:
        raise ConfigError(f"unknown key(s) in {where}: {unknown} (allowed: {sorted(allowed)})")


def _typed(value, expected, where: str):
    """Strict JSON typing: no bool-as-int, no float-as-int, no numeric strings."""
    if expected is bool:
        ok = isinstance(value, bool)
    elif expected is int:
        ok = isinstance(value, int) and not isinstance(value, bool)
    elif expected is float:
        ok = isinstance(value, (int, float)) and not isinstance(value, bool)
        value = float(value) if ok else value
    elif expected is str:
        ok = isinstance(value, str)
    elif typing.get_origin(expected) is list:
        (item,) = typing.get_args(expected)
        ok = isinstance(value, list)
        if ok:
            value = [_typed(v, item, f"{where}[{i}]") for i, v in enumerate(value)]
    else:  # pragma: no cover - programming error
        raise TypeError(expected)
    if not ok:
        name = getattr(expected, "__name__", str(expected))
        raise ConfigError(f"{where} must be of type {name}, got {value!r}")
    return value


def _build(cls, raw, where: str):
    """Instantiate a flat config dataclass from a JSON object, strictly typed."""
    _expect_dict(raw, where)
    hints = typing.get_type_hints(cls)
    _check_keys(raw, {f.name for f in fields(cls)}, where)
    kwargs = {k: _typed(v, hints[k], f"{where}.{k}") for k, v in raw.items()}
    return cls(**kwargs)
