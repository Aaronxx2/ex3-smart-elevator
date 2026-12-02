"""Simulation parameters: loading, defaults and validation of the JSON config."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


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
        b = data.get("building", {})
        e = data.get("elevators", {})
        tr = data.get("traffic", {})
        s = data.get("simulation", {})
        esp = data.get("esp", {})
        periods = [
            TrafficPeriod(
                start=int(p["start"]),
                end=int(p["end"]),
                rate_per_minute=float(p["rate_per_minute"]),
                mix=TrafficMix(**p.get("mix", {})),
                name=p.get("name", ""),
            )
            for p in tr.get("periods", [])
        ]
        cfg = SimConfig(
            name=data.get("name", "default"),
            building=BuildingConfig(**b),
            elevators=ElevatorsConfig(**e),
            traffic=TrafficConfig(
                seed=int(tr.get("seed", 42)),
                duration=int(tr.get("duration", 3600)),
                periods=periods,
            ),
            simulation=SimulationSettings(**s),
            esp=EspConfig(**esp),
        )
        if not cfg.elevators.initial_floors:
            cfg.elevators.initial_floors = [cfg.building.lobby_floor] * cfg.elevators.count
        cfg.validate()
        return cfg

    @staticmethod
    def load(path: str | Path) -> "SimConfig":
        with open(path, encoding="utf-8") as fh:
            return SimConfig.from_dict(json.load(fh))

    # --------------------------------------------------------------- validation
    def validate(self) -> None:
        b, e, tr = self.building, self.elevators, self.traffic
        if b.floors < 2:
            raise ConfigError("building.floors must be >= 2")
        if not 0 <= b.lobby_floor < b.floors:
            raise ConfigError("building.lobby_floor must be inside the building")
        if e.count < 1:
            raise ConfigError("elevators.count must be >= 1")
        if e.capacity < 1:
            raise ConfigError("elevators.capacity must be >= 1")
        if e.floor_travel_time < 1:
            raise ConfigError("elevators.floor_travel_time must be >= 1")
        if e.stop_time < 0:
            raise ConfigError("elevators.stop_time must be >= 0")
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
        if self.simulation.max_drain_time < 0:
            raise ConfigError("simulation.max_drain_time must be >= 0")
