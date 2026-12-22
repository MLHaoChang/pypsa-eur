"""A generating plant at its connection: the class rule, and the reactive check it is not judged by."""

import json

import pandas as pd
import pytest

from gridspine.drivers.campus_study import (
    draft_from_project,
    invest_campus,
    prepare_campus,
    rank_campus,
    size_campus,
)
from gridspine.ingest.campus import build_campus, is_generating_plant
from gridspine.schema.contracts import ContractError
from gridspine.static.campus_compliance import GENERATING_PLANT
from tests.gridspine.test_campus_compliance import inputs, report
from tests.gridspine.test_campus_hourly import solved_hub


def u(kind, p=10.0):
    return {"kind": kind, "p_mw": {"value": p, "source": "assumed"}}


@pytest.mark.parametrize(
    "units, plant",
    [
        ({"w": u("wind"), "b": u("bess")}, True),
        ({"b": u("bess")}, True),  # charging is no load of its own
        (
            {"w": u("wind", 500.0), "l": u("load", 1.0)},
            False,
        ),  # exports far more than it imports
        ({"w": u("wind"), "l": u("load", 0.0)}, True),
        (
            {"w": {"kind": "wind", "p_mw": 5.0}, "l": {"kind": "load", "p_mw": 5.0}},
            False,
        ),  # plain numbers
    ],
)
def test_a_site_with_no_load_of_its_own_is_a_generating_plant(units, plant):
    assert is_generating_plant(units) is plant
    assert is_generating_plant(units, not plant) is (
        not plant
    )  # the campus file's answer wins


@pytest.mark.parametrize("bad", ["yes", 1, "false"])
def test_a_stated_class_that_is_not_true_or_false_is_refused(bad):
    with pytest.raises(ContractError, match="generating_plant"):
        is_generating_plant({}, bad)


@pytest.mark.parametrize("q", [0.0, 25.0])
def test_a_generating_plant_neither_passes_nor_fails_the_demand_limit(q):
    reactive = inputs()["reactive"].assign(
        q0_mvar=[0.0, q], q_final_mvar=[0.0, q], compliant_without=[True, q == 0.0]
    )
    req = {**inputs()["requirement"], "generating_plant": True}
    row = report(reactive=reactive, requirement=req).loc["pcc_reactive"]
    assert row["status_as_is"] == row["status_with_measures"] == "unknown"
    assert row["value"] == q and pd.isna(row["limit"]) and "DCC" not in row["clause"]
    assert (
        row["detail"].startswith(GENERATING_PLANT)
        and "4 Mvar capacitive" in row["detail"]
    )
    demand = report(reactive=reactive).loc["pcc_reactive"]
    assert demand["status_as_is"] == ("pass" if q == 0.0 else "fail")


def _run(tmp_path, change=None, stated=None):
    project = tmp_path / "network.nc"
    n = solved_hub(periods=[2030, 2040])
    if change:
        change(n)
    n.export_to_netcdf(str(project))
    spec = draft_from_project(project).spec
    if stated is not None:
        spec["campus"]["pcc"]["generating_plant"] = stated
    run = tmp_path / "run"
    prepare_campus(run, spec, project)
    rank_campus(run, k=1)
    return spec, run, size_campus(run)


def _export(n):
    for t in ("p0", "p1"):
        n.links_t[t]["grid_import"] = -n.links_t[t]["grid_import"]


def test_a_site_with_load_is_a_demand_site_and_its_draft_does_not_say_so(tmp_path):
    spec, run, out = _run(tmp_path)
    assert (
        "generating_plant" not in spec["campus"]["pcc"]
        and "generating_plant" not in out["requirement"]
    )
    assert not build_campus(spec).generating_plant
    assert out["compliance"].set_index("check").at["pcc_reactive", "status_as_is"] in (
        "pass",
        "fail",
    )


def test_a_generating_plant_is_not_judged_in_both_tables(tmp_path):
    _, run, out = _run(tmp_path, stated=True)
    assert (
        json.loads((run / "campus_requirement.json").read_text())["generating_plant"]
        is True
    )
    for table in (out["compliance"], invest_campus(run)["compliance"]):
        row = table.set_index("check").loc["pcc_reactive"]
        assert row["status_as_is"] == row["status_with_measures"] == "unknown"
        assert row["detail"].startswith(GENERATING_PLANT)


def test_the_reference_capacity_says_export_when_the_largest_exchange_is_one(tmp_path):
    _, _, out = _run(tmp_path, change=_export)
    assert (
        out["requirement"]["p_ref_from"]
        == "peak export over every hour of the prepared periods"
    )


def test_a_project_without_a_load_drafts_the_class_where_it_can_be_changed(tmp_path):
    project = tmp_path / "network.nc"
    n = solved_hub(periods=[2030, 2040])
    n.remove("Load", n.loads.index)
    gone = [x for x in n.links.index if not str(x).startswith("grid")]
    n.remove("Link", gone)
    n.export_to_netcdf(str(project))
    spec = draft_from_project(project).spec
    assert not any(v["kind"] == "load" for v in spec["campus"]["units"].values())
    assert (
        spec["campus"]["pcc"]["generating_plant"] is True
        and build_campus(spec).generating_plant
    )
    spec["campus"]["pcc"]["generating_plant"] = False
    assert not build_campus(spec).generating_plant
