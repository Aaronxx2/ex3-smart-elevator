import copy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from elevator_sim.config import SimConfig  # noqa: E402

BASE = {
    "name": "test",
    "building": {"floors": 10, "lobby_floor": 0},
    "elevators": {"count": 2, "capacity": 4, "floor_travel_time": 2, "stop_time": 8},
    "traffic": {"seed": 7, "duration": 600, "periods": [
        {"start": 0, "end": 600, "rate_per_minute": 6, "mix": {"up": 0.5, "down": 0.3, "inter": 0.2}}]},
    "simulation": {"allocator": "eta", "max_drain_time": 3600},
}


def make_cfg(**overrides) -> SimConfig:
    data = copy.deepcopy(BASE)
    for section, values in overrides.items():
        if isinstance(values, dict):
            data.setdefault(section, {}).update(values)
        else:
            data[section] = values
    return SimConfig.from_dict(data)


@pytest.fixture
def cfg() -> SimConfig:
    return make_cfg()


@pytest.fixture
def default_cfg() -> SimConfig:
    return SimConfig.load(ROOT / "config" / "simulation.json")
