import pytest

from elevator_sim.config import ConfigError
from tests.conftest import make_cfg


def test_default_json_loads(default_cfg):
    assert default_cfg.building.floors == 20
    assert default_cfg.elevators.count == len(default_cfg.elevators.initial_floors)
    assert len(default_cfg.traffic.periods) == 3


def test_initial_floors_default_to_lobby(cfg):
    assert cfg.elevators.initial_floors == [0, 0]


@pytest.mark.parametrize("section,values", [
    ("building", {"floors": 1}),
    ("building", {"lobby_floor": 10}),
    ("elevators", {"count": 0}),
    ("elevators", {"capacity": 0}),
    ("elevators", {"floor_travel_time": 0}),
    ("elevators", {"initial_floors": [0]}),
    ("elevators", {"initial_floors": [0, 99]}),
    ("traffic", {"periods": [{"start": 0, "end": 9999, "rate_per_minute": 1, "mix": {"up": 1}}]}),
    ("traffic", {"periods": [{"start": 0, "end": 10, "rate_per_minute": -1, "mix": {"up": 1}}]}),
    ("traffic", {"periods": [{"start": 0, "end": 10, "rate_per_minute": 1,
                              "mix": {"up": 0, "down": 0, "inter": 0}}]}),
])
def test_invalid_configs_are_rejected(section, values):
    with pytest.raises(ConfigError):
        make_cfg(**{section: values})
