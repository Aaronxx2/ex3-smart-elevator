"""The shared class contract (contract/CONTRACT.md): data types and strict parsing.

Everything that crosses a component boundary uses these types:
  SimulationConfig  configuration file (seed + building), sent once to the algorithm
  ElevatorState     state report of one car, simulator -> algorithm
  Request           one passenger call (destination dispatch), simulator -> algorithm
  Response          the algorithm's decision, algorithm -> simulator

Parsing is strict, as the contract requires: unknown keys, missing keys and
wrong types are errors. The checks the JSON schema cannot express (section 13
of the contract) are done in ``SimulationConfig.check_rules`` and
``check_request``. Every error is a ``ContractError`` naming the faulty path.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

BUILDING_TYPES = ("office", "residential", "hotel", "hospital", "mixed")

# Practical bounds (not in the contract) so that a config can never make the
# simulator or the ESP32 allocate absurd amounts of memory.
MAX_FLOOR_ABS = 1000          # floors are in [-1000, 1000]
MAX_ELEVATORS = 16


class ContractError(ValueError):
    pass


# ---------------------------------------------------------------- primitives
def _obj(v: Any, path: str) -> dict:
    if not isinstance(v, dict):
        raise ContractError(f"{path}: expected an object, got {type(v).__name__}")
    return v


def _keys(d: dict, path: str, required: tuple, optional: tuple = ()) -> None:
    extra = sorted(set(d) - set(required) - set(optional))
    if extra:
        raise ContractError(f"{path}: unknown key(s) {extra} (extra keys are not allowed)")
    missing = [k for k in required if k not in d]
    if missing:
        raise ContractError(f"{path}: missing required key(s) {missing}")


def _int(v: Any, path: str, minimum: Optional[int] = None) -> int:
    # JSON Schema "integer" also accepts 3.0; booleans are never numbers
    if isinstance(v, bool) or not isinstance(v, (int, float)) or (isinstance(v, float) and not v.is_integer()):
        raise ContractError(f"{path}: expected an integer, got {v!r}")
    v = int(v)
    if minimum is not None and v < minimum:
        raise ContractError(f"{path}: must be >= {minimum}, got {v}")
    return v


def _num(v: Any, path: str, minimum: Optional[float] = None, exclusive: bool = False) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v in (float("inf"), float("-inf")):
        raise ContractError(f"{path}: expected a number, got {v!r}")
    v = float(v)
    if minimum is not None and (v <= minimum if exclusive else v < minimum):
        raise ContractError(f"{path}: must be {'>' if exclusive else '>='} {minimum:g}, got {v:g}")
    return v


def _str(v: Any, path: str, min_length: int = 0) -> str:
    if not isinstance(v, str):
        raise ContractError(f"{path}: expected a string, got {v!r}")
    if len(v) < min_length:
        raise ContractError(f"{path}: must not be empty")
    return v


def _floor(v: Any, path: str) -> int:
    f = _int(v, path)
    if abs(f) > MAX_FLOOR_ABS:
        raise ContractError(f"{path}: floor {f} outside [-{MAX_FLOOR_ABS}, {MAX_FLOOR_ABS}]")
    return f


# ----------------------------------------------------------------- Floors
@dataclass(frozen=True)
class Floors:
    """A set of floors, written as a range {"min", "max"} or as an explicit list."""
    floors: tuple[int, ...]         # sorted, unique
    as_range: bool

    @classmethod
    def parse(cls, v: Any, path: str) -> "Floors":
        if isinstance(v, dict):
            _keys(v, path, ("min", "max"))
            lo, hi = _floor(v["min"], f"{path}.min"), _floor(v["max"], f"{path}.max")
            if hi < lo:                                         # rule 4
                raise ContractError(f"{path}: max ({hi}) must be >= min ({lo})")
            return cls(tuple(range(lo, hi + 1)), True)
        if isinstance(v, list):
            if not v:
                raise ContractError(f"{path}: needs at least one floor")
            fl = [_floor(x, f"{path}[{i}]") for i, x in enumerate(v)]
            if len(set(fl)) != len(fl):
                raise ContractError(f"{path}: duplicate floors")
            return cls(tuple(sorted(fl)), False)
        raise ContractError(f"{path}: expected {{\"min\", \"max\"}} or a list of floors")

    def to_json(self):
        if self.as_range:
            return {"min": self.floors[0], "max": self.floors[-1]}
        return list(self.floors)

    def __contains__(self, f: int) -> bool:
        return f in self._set

    @property
    def _set(self) -> frozenset:
        s = self.__dict__.get("_cache")
        if s is None:
            s = frozenset(self.floors)
            object.__setattr__(self, "_cache", s)
        return s

    @property
    def lowest(self) -> int:
        return self.floors[0]

    @property
    def highest(self) -> int:
        return self.floors[-1]


# ----------------------------------------------------------------- config
@dataclass(frozen=True)
class BoardingTime:
    mean: float
    std: float
    min: float

    def sample(self, z: float) -> float:
        """Boarding time for a standard normal draw z, clamped at ``min``."""
        v = self.mean + self.std * z
        return v if v >= self.min else self.min


@dataclass(frozen=True)
class ElevatorSpec:
    id: str
    floors: Floors
    initial_floor: int
    max_weight_kg: float
    max_persons: int
    door_open_s: float
    door_close_s: float
    max_speed_floors_per_s: float
    acceleration_floors_per_s2: float
    boarding_time_s: BoardingTime

    def serves(self, src: int, dst: int) -> bool:
        return src in self.floors and dst in self.floors

    def capacity(self, passenger_weight_kg: float) -> int:
        """Persons allowed at once: the person limit and the weight limit with an
        assumed weight per passenger (the contract gives no passenger weight)."""
        by_weight = int(self.max_weight_kg // passenger_weight_kg) if passenger_weight_kg > 0 else self.max_persons
        return max(1, min(self.max_persons, by_weight))


@dataclass(frozen=True)
class BuildingMetadata:
    building_type: Optional[str] = None
    lobby_floor: Optional[int] = None
    occupants: Optional[int] = None
    timezone: Optional[str] = None
    notes: Optional[str] = None


@dataclass(frozen=True)
class Building:
    name: str
    floors: Floors
    elevators: tuple[ElevatorSpec, ...]
    address: Optional[str] = None
    metadata: BuildingMetadata = field(default_factory=BuildingMetadata)

    @property
    def lobby(self) -> int:
        """Main entrance: metadata.lobby_floor, else floor 0 if it exists, else the lowest floor."""
        if self.metadata.lobby_floor is not None:
            return self.metadata.lobby_floor
        return 0 if 0 in self.floors else self.floors.lowest


@dataclass(frozen=True)
class SimulationConfig:
    seed: int
    building: Building
    raw: dict = field(default_factory=dict, compare=False, repr=False)   # the parsed JSON

    # ---- parsing
    @classmethod
    def from_dict(cls, d: Any) -> "SimulationConfig":
        d = _obj(d, "config")
        _keys(d, "config", ("seed", "building"))
        seed = _int(d["seed"], "seed")
        b = _obj(d["building"], "building")
        _keys(b, "building", ("name", "floors", "elevators"), ("address", "metadata"))
        name = _str(b["name"], "building.name", 1)
        address = _str(b["address"], "building.address") if "address" in b else None
        floors = Floors.parse(b["floors"], "building.floors")
        meta = BuildingMetadata()
        if "metadata" in b:
            m = _obj(b["metadata"], "building.metadata")
            _keys(m, "building.metadata", (), ("building_type", "lobby_floor", "occupants", "timezone", "notes"))
            bt = m.get("building_type")
            if bt is not None and bt not in BUILDING_TYPES:
                raise ContractError(f"building.metadata.building_type: must be one of {BUILDING_TYPES}, got {bt!r}")
            meta = BuildingMetadata(
                building_type=bt,
                lobby_floor=_floor(m["lobby_floor"], "building.metadata.lobby_floor") if "lobby_floor" in m else None,
                occupants=_int(m["occupants"], "building.metadata.occupants", 0) if "occupants" in m else None,
                timezone=_str(m["timezone"], "building.metadata.timezone") if "timezone" in m else None,
                notes=_str(m["notes"], "building.metadata.notes") if "notes" in m else None,
            )
        elist = b["elevators"]
        if not isinstance(elist, list) or not elist:
            raise ContractError("building.elevators: needs a list with at least one elevator")
        if len(elist) > MAX_ELEVATORS:
            raise ContractError(f"building.elevators: at most {MAX_ELEVATORS} elevators are supported")
        specs = tuple(cls._elevator(e, f"building.elevators[{i}]") for i, e in enumerate(elist))
        cfg = cls(seed, Building(name, floors, specs, address, meta), raw=d)
        cfg.check_rules()
        return cfg

    @staticmethod
    def _elevator(e: Any, p: str) -> ElevatorSpec:
        e = _obj(e, p)
        _keys(e, p, ("id", "floors", "initial_floor", "max_weight_kg", "max_persons", "door_open_s",
                     "door_close_s", "max_speed_floors_per_s", "acceleration_floors_per_s2", "boarding_time_s"))
        bt = _obj(e["boarding_time_s"], f"{p}.boarding_time_s")
        _keys(bt, f"{p}.boarding_time_s", ("mean", "std", "min"))
        return ElevatorSpec(
            id=_str(e["id"], f"{p}.id", 1),
            floors=Floors.parse(e["floors"], f"{p}.floors"),
            initial_floor=_floor(e["initial_floor"], f"{p}.initial_floor"),
            max_weight_kg=_num(e["max_weight_kg"], f"{p}.max_weight_kg", 0, exclusive=True),
            max_persons=_int(e["max_persons"], f"{p}.max_persons", 1),
            door_open_s=_num(e["door_open_s"], f"{p}.door_open_s", 0),
            door_close_s=_num(e["door_close_s"], f"{p}.door_close_s", 0),
            max_speed_floors_per_s=_num(e["max_speed_floors_per_s"], f"{p}.max_speed_floors_per_s", 0, exclusive=True),
            acceleration_floors_per_s2=_num(e["acceleration_floors_per_s2"], f"{p}.acceleration_floors_per_s2",
                                            0, exclusive=True),
            boarding_time_s=BoardingTime(
                mean=_num(bt["mean"], f"{p}.boarding_time_s.mean", 0, exclusive=True),
                std=_num(bt["std"], f"{p}.boarding_time_s.std", 0),
                min=_num(bt["min"], f"{p}.boarding_time_s.min", 0),
            ),
        )

    def check_rules(self) -> None:
        """Section 13 of the contract: rules the schema cannot check."""
        b = self.building
        ids = [e.id for e in b.elevators]
        dup = sorted({i for i in ids if ids.count(i) > 1})
        if dup:                                                                    # rule 1
            raise ContractError(f"building.elevators: duplicate elevator id(s) {dup}")
        for i, e in enumerate(b.elevators):
            p = f"building.elevators[{i}] ({e.id})"
            outside = [f for f in e.floors.floors if f not in b.floors]
            if outside:                                                            # rule 2
                raise ContractError(f"{p}: floors {outside[:5]} are not floors of the building")
            if e.initial_floor not in e.floors:                                    # rule 3
                raise ContractError(f"{p}: initial_floor {e.initial_floor} is not one of its floors")
            if e.boarding_time_s.min > e.boarding_time_s.mean:                     # rule 5
                raise ContractError(f"{p}: boarding_time_s.min must be <= mean")
        lobby = b.metadata.lobby_floor
        if lobby is not None and lobby not in b.floors:                            # rule 7
            raise ContractError(f"building.metadata.lobby_floor {lobby} is not a floor of the building")

    def check_request(self, r: "Request") -> None:
        """Rule 6: src != dst, both floors exist, and some elevator serves both."""
        if r.src == r.dst:
            raise ContractError(f"request {r.request_id}: src and dst are both {r.src}")
        for f in (r.src, r.dst):
            if f not in self.building.floors:
                raise ContractError(f"request {r.request_id}: floor {f} is not a floor of the building")
        if not any(e.serves(r.src, r.dst) for e in self.building.elevators):
            raise ContractError(f"request {r.request_id}: no elevator stops at both {r.src} and {r.dst}")

    def check_response(self, r: "Request", resp: "Response") -> ElevatorSpec:
        """Rule 8: the chosen elevator exists and stops at src and dst."""
        if resp.request_id != r.request_id:
            raise ContractError(f"response for {resp.request_id!r} received for request {r.request_id!r}")
        spec = self.elevator(resp.elevator_id)
        if spec is None:
            raise ContractError(f"request {r.request_id}: unknown elevator {resp.elevator_id!r}")
        if not spec.serves(r.src, r.dst):
            raise ContractError(f"request {r.request_id}: elevator {spec.id} does not stop at both "
                                f"{r.src} and {r.dst}")
        return spec

    def elevator(self, eid: str) -> Optional[ElevatorSpec]:
        for e in self.building.elevators:
            if e.id == eid:
                return e
        return None

    # ---- files
    @classmethod
    def load(cls, path) -> "SimulationConfig":
        path = Path(path)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise ContractError(f"config file {path} not found") from None
        except json.JSONDecodeError as exc:
            raise ContractError(f"{path} is not valid JSON: {exc}") from None
        try:
            return cls.from_dict(data)
        except ContractError as exc:
            raise ContractError(f"{path}: {exc}") from None

    def to_json_line(self) -> str:
        return json.dumps(self.raw, separators=(",", ":"), ensure_ascii=True)


# --------------------------------------------------------------- messages
@dataclass(frozen=True)
class Request:
    request_id: str
    time_s: float
    src: int
    dst: int

    @classmethod
    def from_dict(cls, d: Any) -> "Request":
        d = _obj(d, "Request")
        _keys(d, "Request", ("request_id", "time_s", "src", "dst"))
        return cls(_str(d["request_id"], "request_id", 1), _num(d["time_s"], "time_s", 0),
                   _floor(d["src"], "src"), _floor(d["dst"], "dst"))

    def to_dict(self) -> dict:
        return {"request_id": self.request_id, "time_s": self.time_s, "src": self.src, "dst": self.dst}


@dataclass(frozen=True)
class Response:
    request_id: str
    elevator_id: str

    @classmethod
    def from_dict(cls, d: Any) -> "Response":
        d = _obj(d, "Response")
        _keys(d, "Response", ("request_id", "elevator_id"))
        return cls(_str(d["request_id"], "request_id"), _str(d["elevator_id"], "elevator_id"))

    def to_dict(self) -> dict:
        return {"request_id": self.request_id, "elevator_id": self.elevator_id}


@dataclass(frozen=True)
class ElevatorState:
    elevator_id: str
    time_s: float
    floor: int
    queue: tuple[int, ...]
    persons: Optional[int] = None
    load_kg: Optional[float] = None

    @classmethod
    def from_dict(cls, d: Any) -> "ElevatorState":
        d = _obj(d, "ElevatorState")
        _keys(d, "ElevatorState", ("elevator_id", "time_s", "floor", "queue"), ("persons", "load_kg"))
        q = d["queue"]
        if not isinstance(q, list):
            raise ContractError("queue: expected a list of floors")
        return cls(_str(d["elevator_id"], "elevator_id"), _num(d["time_s"], "time_s", 0),
                   _floor(d["floor"], "floor"), tuple(_floor(x, f"queue[{i}]") for i, x in enumerate(q)),
                   _int(d["persons"], "persons", 0) if "persons" in d else None,
                   _num(d["load_kg"], "load_kg", 0) if "load_kg" in d else None)

    def to_dict(self) -> dict:
        d = {"elevator_id": self.elevator_id, "time_s": self.time_s, "floor": self.floor, "queue": list(self.queue)}
        if self.persons is not None:
            d["persons"] = self.persons
        if self.load_kg is not None:
            d["load_kg"] = self.load_kg
        return d
