import pytest

from elevator_sim.config import ConfigError, SimConfig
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
    # review point 9: typos, wrong types and absurd values must not slip through
    ("building", {"flors": 20}),
    ("building", {"floors": "20"}),
    ("building", {"floors": 20.5}),
    ("building", {"floors": 5000}),
    ("elevators", {"capacity": True}),
    ("elevators", {"count": 17}),
    ("elevators", {"count": 16, "capacity": 40}),   # 640 people > 512 per ESP message
    ("simulation", {"max_prediction_ticks": 0}),
    ("simulation", {"allocator": "magic"}),
    ("esp", {"port": -1}),
    ("esp", {"port": 70000}),
    ("esp", {"timeout_s": 0}),
    ("traffic", {"periods": [{"start": 0, "end": 10, "rate_per_minute": 1, "mix": {"upp": 1}}]}),
    ("traffic", {"periods": [{"end": 10, "rate_per_minute": 1}]}),
    ("traffic", {"periods": "none"}),
    ("traffic", {"seed": 1.5}),
])
def test_invalid_configs_are_rejected(section, values):
    with pytest.raises(ConfigError):
        make_cfg(**{section: values})


def test_unknown_root_key_and_bad_json(tmp_path):
    with pytest.raises(ConfigError, match="unknown key"):
        make_cfg(buildin={"floors": 3})
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(ConfigError, match="not valid JSON"):
        SimConfig.load(bad)
    with pytest.raises(ConfigError, match="not found"):
        SimConfig.load(tmp_path / "missing.json")


def test_float_accepted_where_float_expected():
    cfg = make_cfg(esp={"timeout_s": 1})
    assert cfg.esp.timeout_s == 1.0 and isinstance(cfg.esp.timeout_s, float)
