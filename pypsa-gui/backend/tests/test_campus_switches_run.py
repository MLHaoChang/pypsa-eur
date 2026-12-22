"""A campus with switches from the save to the results: the run ends normally,
each study that does not know switches yet says so in its place, and nothing
of an earlier run stands in for it."""
import pytest
import yaml
from fastapi import HTTPException

from gridspine.schema.switches import NOT_CALCULATED
from services import campus_electrical_service as ce
from tests.test_campus_electrical_service import hub, user_and_db  # noqa: F401  (fixtures)


def with_a_coupler(project, position="closed", **unit):
    """The project's own campus with the load on a second board behind a coupler."""
    spec = yaml.safe_load(ce.draft(project, overwrite=True)["campus_yaml"])
    c = spec["campus"]
    c["buses"]["BOARD"] = {"vn_kv": 20.0}
    c["units"]["DC_LOAD"].update(bus="BOARD", **unit)
    c["switches"] = {"BC": {"kind": "bus_coupler", "from_bus": "MV", "to_bus": "BOARD", "normal_position": position}}
    return yaml.safe_dump(spec, sort_keys=False)


@pytest.mark.parametrize("position", ["closed", "open"])
def test_a_campus_with_switches_runs_and_says_what_is_not_calculated(hub, position):
    ce.save_campus(hub, with_a_coupler(hub, position))
    out = ce.run(hub, {"k": 1})["results"]
    assert out["transformers"] and out["short_circuit"] and out["selection"]
    assert out["not_calculated"] == list(ce.CLOSED_PARTS)
    assert all(out[part]["error"] == NOT_CALCULATED for part in ce.CLOSED_PARTS)
    assert out["investment"] is None and out["cost"] is None and out["compliance_invested"] is None
    rows = {r["check"]: r for r in out["compliance"]}
    if position == "open":  # the load has no supply: never a pass, and no reason to run again
        assert "pass" not in {r["status_as_is"] for r in rows.values()}
        assert out["unsolved"] is None
    assert rows["switch_fault_level"]["status_as_is"] == "unknown"


def test_nothing_of_the_run_before_the_switches_is_left(hub):
    plain = ce.draft(hub)["campus_yaml"]
    before = ce.run(hub, {"k": 1})["results"]
    assert before["harmonic_scan"].get("error") is None and before["investment"] is not None
    assert before["not_calculated"] == [] and before["purchases"] is None
    ce.save_campus(hub, with_a_coupler(hub))
    assert ce.get_state(hub)["stale"]
    after = ce.run(hub, {"k": 1})["results"]
    assert after["harmonic_scan"] == {"error": NOT_CALCULATED} and after["investment"] is None
    # and back again
    ce.save_campus(hub, plain)
    again = ce.run(hub, {"k": 1})["results"]
    assert again["not_calculated"] == [] and again["investment"] is not None


def test_a_run_without_purchases_does_not_call_them_not_calculated(hub):
    ce.save_campus(hub, with_a_coupler(hub))
    out = ce.run(hub, {"k": 1, "invest": False})["results"]
    assert out["purchases"] is None and "purchases" not in out["not_calculated"]


def test_switches_beside_island_data_are_not_saved(hub):
    text = with_a_coupler(hub, island={"critical": True})
    with pytest.raises(HTTPException) as exc:
        ce.save_campus(hub, text)
    assert exc.value.status_code == 422 and str(exc.value.detail).startswith("Not saved: switches together")
