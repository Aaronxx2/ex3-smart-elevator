"""The shared contract: schema conformity, strict parsing and the 8 rules of section 13."""
import json

import pytest

from elevator_sim.config import ConfigError, RunConfig
from elevator_sim.contract import (ContractError, ElevatorState, Request, Response, SimulationConfig)
from tests.conftest import ROOT, building_dict, elevator, make_cfg, make_run, req

SCHEMA = json.loads((ROOT / "contract" / "elevator-contract.schema.json").read_text(encoding="utf-8"))


def schema_validator(definition=None):
    jsonschema = pytest.importorskip("jsonschema")
    schema = dict(SCHEMA)
    if definition:
        schema = {**SCHEMA, "$ref": f"#/$defs/{definition}"}
    return jsonschema.Draft202012Validator(schema)


@pytest.mark.parametrize("path", ["config/building.json", "contract/example.config.json"])
def test_config_files_match_the_schema_and_load(path):
    data = json.loads((ROOT / path).read_text(encoding="utf-8"))
    schema_validator().validate(data)
    cfg = SimulationConfig.load(ROOT / path)
    assert cfg.building.elevators


def test_messages_we_produce_match_the_schema(main_cfg, main_run):
    from elevator_sim.algorithms import EtaInsertion
    from elevator_sim.generator import generate_requests
    from elevator_sim.simulator import Simulator
    reqs = generate_requests(main_cfg, main_run)[:40]
    sim = Simulator(main_cfg, main_run, reqs, EtaInsertion())
    res = sim.run()
    v_req, v_state, v_row = (schema_validator(d) for d in ("Request", "ElevatorState", "OutputCsvRow"))
    for r in reqs:
        v_req.validate(r.to_dict())
    for c in sim.cars:
        v_state.validate(sim._state(c, res.metrics.end_time).to_dict())
    for row in res.rows:
        v_row.validate(dict(row.__dict__))


def test_floors_range_and_list():
    cfg = make_cfg([elevator("A"), elevator("X", [0, 5, 9])])
    a, x = cfg.building.elevators
    assert a.floors.floors == tuple(range(10)) and x.floors.floors == (0, 5, 9)
    assert x.serves(0, 9) and not x.serves(0, 4)


def test_lobby_defaults():
    d = building_dict()
    del d["building"]["metadata"]
    assert SimulationConfig.from_dict(d).building.lobby == 0
    d["building"]["floors"] = {"min": 3, "max": 9}
    for e in d["building"]["elevators"]:
        e["floors"], e["initial_floor"] = {"min": 3, "max": 9}, 3
    assert SimulationConfig.from_dict(d).building.lobby == 3


def test_capacity_uses_persons_and_weight():
    cfg = make_cfg([elevator("A", max_persons=13, max_weight_kg=1000)])
    e = cfg.building.elevators[0]
    assert e.capacity(75) == 13
    assert e.capacity(100) == 10        # weight is the binding limit


# ------------------------------------------------------- strictness
@pytest.mark.parametrize("mutate, msg", [
    (lambda d: d.update(extra=1), "unknown key"),
    (lambda d: d["building"].update(color="red"), "unknown key"),
    (lambda d: d["building"]["elevators"][0].update(speed=2), "unknown key"),
    (lambda d: d["building"]["metadata"].update(owner="x"), "unknown key"),
    (lambda d: d["building"]["elevators"][0]["boarding_time_s"].update(max=3), "unknown key"),
    (lambda d: d.pop("seed"), "missing"),
    (lambda d: d["building"]["elevators"][0].pop("door_open_s"), "missing"),
    (lambda d: d.update(seed=True), "integer"),
    (lambda d: d.update(seed=1.5), "integer"),
    (lambda d: d["building"]["elevators"][0].update(max_persons="4"), "integer"),
    (lambda d: d["building"]["elevators"][0].update(door_open_s=-1), ">="),
    (lambda d: d["building"]["elevators"][0].update(max_speed_floors_per_s=0), ">"),
    (lambda d: d["building"]["elevators"][0].update(max_persons=0), ">="),
    (lambda d: d["building"].update(name=""), "empty"),
    (lambda d: d["building"].update(elevators=[]), "at least one"),
    (lambda d: d["building"].update(floors=[]), "at least one"),
    (lambda d: d["building"].update(floors=[0, 1, 1]), "duplicate"),
    (lambda d: d["building"]["metadata"].update(building_type="castle"), "building_type"),
])
def test_invalid_configs_are_rejected(mutate, msg):
    d = building_dict()
    mutate(d)
    with pytest.raises(ContractError, match=msg):
        SimulationConfig.from_dict(d)


def test_integer_valued_float_is_an_integer():
    d = building_dict()
    d["seed"] = 7.0
    assert SimulationConfig.from_dict(d).seed == 7


# --------------------------------------------------------- 8 rules
def test_rule1_unique_ids():
    with pytest.raises(ContractError, match="duplicate elevator id"):
        make_cfg([elevator("A"), elevator("A")])


def test_rule2_elevator_floors_inside_building():
    with pytest.raises(ContractError, match="not floors of the building"):
        make_cfg([elevator("A", {"min": 0, "max": 12})])


def test_rule3_initial_floor_served():
    with pytest.raises(ContractError, match="initial_floor"):
        make_cfg([elevator("A", [0, 5], initial_floor=3)])


def test_rule4_range_order():
    with pytest.raises(ContractError, match="max .* must be >= min"):
        make_cfg(floors={"min": 5, "max": 2})


def test_rule5_boarding_min_le_mean():
    with pytest.raises(ContractError, match="min must be <= mean"):
        make_cfg([elevator("A", boarding_time_s={"mean": 1.0, "std": 0.1, "min": 2.0})])


def test_rule6_requests():
    cfg = make_cfg([elevator("A", [0, 1, 2]), elevator("B", [0, 8, 9])])
    cfg.check_request(req("ok", 0, 0, 9))
    for bad, msg in [(req("x", 0, 3, 3), "both"), (req("x", 0, 0, 42), "not a floor"),
                     (req("x", 0, 1, 9), "no elevator stops")]:
        with pytest.raises(ContractError, match=msg):
            cfg.check_request(bad)


def test_rule7_lobby_in_building():
    d = building_dict()
    d["building"]["metadata"]["lobby_floor"] = 30
    with pytest.raises(ContractError, match="lobby_floor"):
        SimulationConfig.from_dict(d)


def test_rule8_response():
    cfg = make_cfg([elevator("A", [0, 1, 2]), elevator("B", [0, 8, 9])])
    r = req("R1", 0, 0, 9)
    assert cfg.check_response(r, Response("R1", "B")).id == "B"
    for resp, msg in [(Response("R1", "A"), "does not stop"), (Response("R1", "Z"), "unknown elevator"),
                      (Response("R2", "B"), "received for")]:
        with pytest.raises(ContractError, match=msg):
            cfg.check_response(r, resp)


# --------------------------------------------------------- messages
def test_messages_round_trip_and_are_strict():
    s = ElevatorState("E1", 3.5, 2, (4, 7), 3, 225.0)
    assert ElevatorState.from_dict(s.to_dict()) == s
    assert ElevatorState.from_dict({"elevator_id": "E1", "time_s": 0, "floor": 0, "queue": []}).persons is None
    r = Request("R1", 3.1, 0, 7)
    assert Request.from_dict(r.to_dict()) == r
    with pytest.raises(ContractError, match="unknown key"):
        Request.from_dict({**r.to_dict(), "priority": 1})
    with pytest.raises(ContractError, match=">="):
        Request.from_dict({**r.to_dict(), "time_s": -1})
    with pytest.raises(ContractError, match="missing"):
        Response.from_dict({"request_id": "R1"})


def test_config_json_line_is_the_original_document(main_cfg):
    assert json.loads(main_cfg.to_json_line()) == json.loads((ROOT / "config" / "building.json").read_text())


def test_load_errors(tmp_path):
    with pytest.raises(ContractError, match="not found"):
        SimulationConfig.load(tmp_path / "missing.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{", encoding="utf-8")
    with pytest.raises(ContractError, match="not valid JSON"):
        SimulationConfig.load(bad)


# ------------------------------------------------------- run config
def test_run_config_loads_and_is_strict(main_run):
    assert main_run.simulation.algorithm == "eta"
    with pytest.raises(ConfigError, match="unknown key"):
        make_run(simulation={"speed": 2})
    with pytest.raises(ConfigError, match="must be float"):
        make_run(simulation={"max_drain_s": "10"})
    with pytest.raises(ConfigError, match="algorithm"):
        make_run(simulation={"algorithm": "magic"})
    with pytest.raises(ConfigError, match="serial_port"):
        make_run(esp={"transport": "serial"})
    with pytest.raises(ConfigError, match="start_s < end_s"):
        RunConfig.from_dict({"traffic": {"periods": [{"start_s": 5, "end_s": 1, "rate_per_minute": 1}]}})
