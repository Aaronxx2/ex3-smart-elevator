import copy
from pathlib import Path

import pytest

from elevator_sim.config import RunConfig
from elevator_sim.contract import Request, SimulationConfig

ROOT = Path(__file__).resolve().parents[1]


def elevator(eid="A", floors=None, **kw) -> dict:
    e = {"id": eid, "floors": floors if floors is not None else {"min": 0, "max": 9}, "initial_floor": 0,
         "max_weight_kg": 400, "max_persons": 4, "door_open_s": 2.0, "door_close_s": 2.0,
         "max_speed_floors_per_s": 1.0, "acceleration_floors_per_s2": 0.5,
         "boarding_time_s": {"mean": 1.0, "std": 0.0, "min": 0.5}}
    e.update(kw)
    return e


def building_dict(elevators=None, **kw) -> dict:
    b = {"name": "test", "floors": {"min": 0, "max": 9}, "metadata": {"lobby_floor": 0},
         "elevators": elevators if elevators is not None else [elevator("A"), elevator("B")]}
    b.update(kw)
    return {"seed": 7, "building": b}


def make_cfg(elevators=None, **kw) -> SimulationConfig:
    return SimulationConfig.from_dict(building_dict(elevators, **kw))


RUN = {"traffic": {"duration_s": 600, "periods": [
    {"start_s": 0, "end_s": 600, "rate_per_minute": 6, "mix": {"up": 0.5, "down": 0.3, "inter": 0.2}}]},
    "simulation": {"algorithm": "eta", "max_drain_s": 3600}}


def make_run(**sections) -> RunConfig:
    d = copy.deepcopy(RUN)
    for k, v in sections.items():
        d.setdefault(k, {}).update(v)
    return RunConfig.from_dict(d)


def req(rid, t, src, dst) -> Request:
    return Request(rid, float(t), src, dst)


@pytest.fixture
def cfg() -> SimulationConfig:
    return make_cfg()


@pytest.fixture
def run() -> RunConfig:
    return make_run()


@pytest.fixture
def main_cfg() -> SimulationConfig:
    return SimulationConfig.load(ROOT / "config" / "building.json")


@pytest.fixture
def main_run() -> RunConfig:
    return RunConfig.load(ROOT / "config" / "run.json")
