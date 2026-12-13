"""Run settings: everything that is NOT part of the shared contract.

The building (floors, elevators, physics) and the seed come from the contract
file (contract.SimulationConfig). The contract forbids extra keys there, so the
settings of this program live in a second JSON file, ``config/run.json``:

    traffic     request generator: duration and traffic periods
    simulation  algorithm, drain time, assumed passenger weight, GUI sampling
    esp         link to the ESP32 / emulator

Parsing is strict like the contract: unknown keys and wrong types are errors.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .contract import ContractError

ALGORITHM_CHOICES = ("round_robin", "nearest", "nearest_load", "eta_own", "eta", "remote")


class ConfigError(ContractError):
    pass


@dataclass
class TrafficMix:
    up: float = 0.4       # lobby -> other floor
    down: float = 0.4     # other floor -> lobby
    inter: float = 0.2    # other floor -> other floor

    def normalized(self) -> tuple[float, float, float]:
        s = self.up + self.down + self.inter
        return self.up / s, self.down / s, self.inter / s


@dataclass
class TrafficPeriod:
    start_s: float
    end_s: float
    rate_per_minute: float
    mix: TrafficMix = field(default_factory=TrafficMix)
    name: str = ""


@dataclass
class TrafficConfig:
    duration_s: float = 3600.0
    periods: list[TrafficPeriod] = field(default_factory=list)


@dataclass
class SimulationSettings:
    algorithm: str = "eta"
    max_drain_s: float = 3600.0        # time allowed after the last call to empty the building
    passenger_weight_kg: float = 75.0  # the contract has no passenger weight: assumed for max_weight_kg
    frame_interval_s: float = 0.5      # GUI sampling period


@dataclass
class EspConfig:
    host: str = "127.0.0.1"
    port: int = 5000
    timeout_s: float = 2.0
    retries: int = 2                 # extra attempts (new connection each) per message
    retry_interval_s: float = 5.0    # after a failure, decide locally for this long
    fallback: bool = True            # decide locally when the ESP is unreachable
    transport: str = "tcp"           # "tcp" (WiFi) or "serial" (USB cable)
    serial_port: str = ""            # e.g. "COM5" or "/dev/ttyACM0", for transport "serial"
    baudrate: int = 115200


@dataclass
class RunConfig:
    traffic: TrafficConfig = field(default_factory=TrafficConfig)
    simulation: SimulationSettings = field(default_factory=SimulationSettings)
    esp: EspConfig = field(default_factory=EspConfig)
    name: str = "run"

    @classmethod
    def from_dict(cls, d: Any) -> "RunConfig":
        d = _expect_dict(d, "run config")
        _check_keys(d, "run config", {"name", "traffic", "simulation", "esp"})
        cfg = cls()
        if "name" in d:
            cfg.name = _typed(d["name"], str, "name")
        if "traffic" in d:
            t = _expect_dict(d["traffic"], "traffic")
            _check_keys(t, "traffic", {"duration_s", "periods"})
            cfg.traffic = TrafficConfig(
                duration_s=_typed(t.get("duration_s", 3600), float, "traffic.duration_s"),
                periods=[_period(p, f"traffic.periods[{i}]")
                         for i, p in enumerate(_typed(t.get("periods", []), list, "traffic.periods"))])
        if "simulation" in d:
            cfg.simulation = _build(SimulationSettings, d["simulation"], "simulation")
        if "esp" in d:
            cfg.esp = _build(EspConfig, d["esp"], "esp")
        cfg.validate()
        return cfg

    @classmethod
    def load(cls, path) -> "RunConfig":
        path = Path(path)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise ConfigError(f"run config {path} not found") from None
        except json.JSONDecodeError as exc:
            raise ConfigError(f"{path} is not valid JSON: {exc}") from None
        try:
            return cls.from_dict(data)
        except ConfigError as exc:
            raise ConfigError(f"{path}: {exc}") from None

    def validate(self) -> None:
        t, s, esp = self.traffic, self.simulation, self.esp
        if t.duration_s <= 0:
            raise ConfigError("traffic.duration_s must be > 0")
        for i, p in enumerate(t.periods):
            if not 0 <= p.start_s < p.end_s:
                raise ConfigError(f"traffic.periods[{i}]: need 0 <= start_s < end_s")
            if p.rate_per_minute < 0:
                raise ConfigError(f"traffic.periods[{i}].rate_per_minute must be >= 0")
            m = p.mix
            if min(m.up, m.down, m.inter) < 0 or m.up + m.down + m.inter <= 0:
                raise ConfigError(f"traffic.periods[{i}].mix: weights must be >= 0 with a positive sum")
        if s.algorithm not in ALGORITHM_CHOICES:
            raise ConfigError(f"simulation.algorithm must be one of {ALGORITHM_CHOICES}")
        if s.max_drain_s <= 0 or s.passenger_weight_kg <= 0 or s.frame_interval_s <= 0:
            raise ConfigError("simulation.max_drain_s, passenger_weight_kg and frame_interval_s must be > 0")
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


# ------------------------------------------------------------------ helpers
def _expect_dict(v, where: str) -> dict:
    if not isinstance(v, dict):
        raise ConfigError(f"{where} must be an object")
    return v


def _check_keys(d: dict, where: str, allowed: set) -> None:
    unknown = sorted(set(d) - allowed)
    if unknown:
        raise ConfigError(f"unknown key(s) in {where}: {', '.join(unknown)}")


def _typed(v, typ, where: str):
    """Strict type check; an int is accepted for a float field, a bool never is."""
    if isinstance(v, bool) and typ is not bool:
        raise ConfigError(f"{where} must be {typ.__name__}, got a boolean")
    if typ is float and isinstance(v, int):
        return float(v)
    if not isinstance(v, typ):
        raise ConfigError(f"{where} must be {typ.__name__}, got {type(v).__name__}")
    return v


def _build(cls, d, where: str):
    d = _expect_dict(d, where)
    fields = cls.__dataclass_fields__
    _check_keys(d, where, set(fields))
    obj = cls()
    for k, v in d.items():
        default = getattr(obj, k)
        setattr(obj, k, _typed(v, type(default), f"{where}.{k}"))
    return obj


def _period(p, where: str) -> TrafficPeriod:
    p = _expect_dict(p, where)
    _check_keys(p, where, {"name", "start_s", "end_s", "rate_per_minute", "mix"})
    for k in ("start_s", "end_s", "rate_per_minute"):
        if k not in p:
            raise ConfigError(f"{where}: missing {k}")
    return TrafficPeriod(
        start_s=_typed(p["start_s"], float, f"{where}.start_s"),
        end_s=_typed(p["end_s"], float, f"{where}.end_s"),
        rate_per_minute=_typed(p["rate_per_minute"], float, f"{where}.rate_per_minute"),
        mix=_build(TrafficMix, p.get("mix", {}), f"{where}.mix"),
        name=_typed(p.get("name", ""), str, f"{where}.name"),
    )
