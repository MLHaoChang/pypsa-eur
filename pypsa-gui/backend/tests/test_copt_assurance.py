"""copt-screening/1 (checked-results S4b): the COPT screening LOLE and EUE.

Hand fleet {60 MW q 0.1, 40 MW q 0.2}: available 100 MW with 0.72, 60 with 0.18,
40 with 0.08, 0 with 0.02. Each fixture is also checked against GET /results/copt.
"""

# ruff: noqa: F811 -- imported shared fixtures.
import pandas as pd
import pytest

from harness.copt_calculations import REL_TOLERANCE
from tests.assurance_acceptance.support import approval, public_text
from tests.test_answer_assurance import checked  # noqa: F401
from tests.test_assurance_metrics import NumericalProvider
from tests.test_workflow_tools import baseline  # noqa: F401

PROFILE = "copt-screening/1"


@pytest.fixture(autouse=True)
def private_store(tmp_path, monkeypatch):
    monkeypatch.setenv("PYPSAGUI_APP_DATA_DIR", str(tmp_path / "appdata"))
    monkeypatch.setenv("PYPSA_GUI_ANSWER_ASSURANCE_PROFILES", PROFILE)


def fleet(ctx, load, wind):
    n = ctx.network
    n.remove("Generator", "G1")
    n.snapshot_weightings.loc[:, :] = 3.0
    n.add("Carrier", ["gas", "wind"])
    n.add("Generator", "thermal1", bus="B1", carrier="gas", p_nom=60, outage_rate_value=0.1,
          outage_rate_basis="EFORd", mttr_hours=50.0)
    n.add("Generator", "thermal2", bus="B1", carrier="gas", p_nom=40, outage_rate_value=0.2,
          outage_rate_basis="EFORd", mttr_hours=40.0)
    n.add("Generator", "windfarm", bus="B1", carrier="wind", p_nom=50)
    n.generators_t.p_max_pu = pd.DataFrame({"windfarm": wind}, index=n.snapshots)
    n.loads_t.p_set = pd.DataFrame({"L1": load}, index=n.snapshots)
    return ctx


@pytest.fixture
def classical(baseline):
    """Residual 100 - 30 = 70 MW, then 100 MW."""
    return fleet(baseline[0], load=[100.0, 100.0], wind=[0.6, 0.0])


@pytest.fixture
def on_the_grid(baseline):
    """Residual exactly 60 MW (90 - 30), then 60 MW + 1e-13 (inside the engine's 1e-12 snap)."""
    return fleet(baseline[0], load=[90.0, 60.0000000000001], wind=[0.6, 0.0])


def ask(checked, ctx, values):
    scope = {"version": 1, "profile": PROFILE, "project_id": ctx.project_uuid,
             "entity_id": "network", "retain": False}
    return checked.run(NumericalProvider(values), message="Check the COPT.", checked_scope=scope)


def answered(checked, frames):
    record = approval(frames)
    response = checked.client.get("/api/chat/answers/" + record["answer_id"])
    assert response.status_code == 200, response.text
    return {b["metric"]: b["value"] for b in response.json()["blocks"]}


def reasons(frames):
    return {s["metric"]: s["reason"] for s in approval(frames)["receipt"]["result_slots"]
            if s["disposition"] != "answered"}


def published(ctx, expected):
    from harness import calculations

    scope = {"version": 1, "profile": PROFILE, "entity_id": "network"}
    facts, _ = calculations.scoped_calculate(calculations.scoped_source(ctx, scope), scope)
    values = {f["metric"]: f["value"] for f in facts}
    assert values == pytest.approx(expected, rel=1e-12, abs=1e-12)
    return values


def engine():
    import routers.results as R

    return R.get_copt()["metrics"]


def test_the_classical_fleet_by_hand_and_as_the_tab_has_it(classical, checked):
    # LOLP(70) = P[< 70] = 0.18 + 0.08 + 0.02 = 0.28; LOLP(100) = 1 - 0.72 = 0.28; LOLE = 3 x 0.56.
    # EUE(70) = 10 x 0.18 + 30 x 0.08 + 70 x 0.02 = 5.6; EUE(100) = 40 x 0.18 + 60 x 0.08 + 100 x 0.02 = 14.
    values = published(classical, {"screening_lole": 1.68, "screening_eue": 58.8, "screening_lolp_max": 0.28})
    tab = engine()
    assert (tab["lole_hours"], tab["eue_mwh"], tab["lolp_max"]) == pytest.approx((1.68, 58.8, 0.28))
    frames = ask(checked, classical, values)
    assert answered(checked, frames) == values
    assert answered(checked, frames) == pytest.approx(
        {"screening_lole": 1.68, "screening_eue": 58.8, "screening_lolp_max": 0.28}, rel=REL_TOLERANCE)
    text = public_text(frames)
    assert "not a statutory standard" in text and "equals the residual load is not a loss" in text


def test_capacity_equal_to_the_load_is_not_a_loss_and_the_snap_holds(on_the_grid, checked):
    # P[< 60] = 0.08 + 0.02 = 0.1 in both hours; EUE(60) = 20 x 0.08 + 60 x 0.02 = 2.8 (+ ~1e-13).
    values = published(on_the_grid, {"screening_lole": 0.6, "screening_eue": 16.8, "screening_lolp_max": 0.1})
    assert answered(checked, ask(checked, on_the_grid, values)) == values


def refused(checked, ctx):
    return set(reasons(ask(checked, ctx, {})).values())


def test_a_profiled_unit_is_outside_the_plain_table(classical, checked):
    classical.network.generators_t.p_max_pu["thermal1"] = [1.0, 0.5]
    assert refused(checked, classical) == {"copt_conventions_not_reproduced"}


def test_a_plant_of_several_units_is_outside_the_plain_table(classical, checked):
    classical.network.generators.at["thermal1", "p_nom_mod"] = 10.0
    assert refused(checked, classical) == {"copt_conventions_not_reproduced"}


def test_a_folded_static_availability_is_outside_the_plain_table(classical, checked):
    classical.network.generators.at["thermal1", "p_max_pu"] = 0.8
    assert refused(checked, classical) == {"copt_conventions_not_reproduced"}


def test_a_capacity_off_the_grid_is_outside_the_plain_table(classical, checked):
    classical.network.generators.at["thermal1", "p_nom"] = 60.5
    frames = ask(checked, classical, {})
    assert set(reasons(frames).values()) == {"copt_conventions_not_reproduced"}
    said = detail(frames)  # why, and the app's own figures (E7-02)
    assert "only units of whole MW" in said["why"]
    assert said["app_figures"]["screening_lole_h"] == engine()["lole_hours"]


def test_no_fleet_is_named(classical, checked):
    # A blank rate falls back to the carrier default, so only a fleet with no unit is empty.
    classical.network.remove("Generator", ["thermal1", "thermal2"])
    assert refused(checked, classical) == {"no_copt_fleet"}


def test_an_unusable_rate_is_named(classical, checked):
    classical.network.generators.at["thermal1", "outage_rate_value"] = 1.5
    assert refused(checked, classical) == {"unusable_outage_rate"}


def test_a_refused_basis_is_named_by_its_own_code(classical, checked):
    # The real fleet walk refuses the basis; nothing is patched to raise (GK B (100), (106)).
    classical.network.generators.at["thermal1", "outage_rate_basis"] = "EAF"
    assert refused(checked, classical) == {"unusable_outage_basis"}


def test_a_rate_of_one_is_still_an_unusable_rate(classical, checked):
    classical.network.generators.at["thermal1", "outage_rate_value"] = 1.0
    assert refused(checked, classical) == {"unusable_outage_rate"}


def test_with_both_causes_the_basis_is_named(classical, checked):
    # fleet_and_residual refuses a basis before it raises the rate error, so the basis is the first gate failed.
    classical.network.generators.at["thermal1", "outage_rate_basis"] = "EAF"
    classical.network.generators.at["thermal2", "outage_rate_value"] = 1.5
    assert refused(checked, classical) == {"unusable_outage_basis"}


def detail(frames):
    scope = approval(frames)["receipt"]["request_scope"]
    return scope.get("refusal_detail")


def test_the_chat_payload_carries_the_code_and_the_asset_and_basis_as_fields(classical, checked):
    classical.network.generators.at["thermal1", "outage_rate_basis"] = "EAF"
    frames = ask(checked, classical, {})
    assert set(reasons(frames).values()) == {"unusable_outage_basis"}
    assert detail(frames) == {"assets": [{"asset": "thermal1", "basis": "EAF"}], "more": 0}
    # The data is never worded into prose the model reads.
    receipt = str(approval(frames)["receipt"]["result_slots"]) + str(approval(frames)["receipt"].get("limitations", ""))
    assert "EAF" not in receipt and "thermal1" not in receipt


def test_a_rate_refusal_carries_no_basis_detail(classical, checked):
    classical.network.generators.at["thermal1", "outage_rate_value"] = 1.0
    assert detail(ask(checked, classical, {})) is None


def test_the_forwarded_assets_are_capped_and_the_rest_counted(classical, checked):
    n = classical.network
    for i in range(23):
        n.add("Generator", f"g{i}" + "x" * 100, bus="B1", carrier="gas", p_nom=1, outage_rate_value=0.1,
              outage_rate_basis="EAF" + "y" * 100)
    got = detail(ask(checked, classical, {}))
    assert len(got["assets"]) == 20 and got["more"] == 3
    assert all(len(e["asset"]) <= 64 and len(e["basis"]) <= 64 for e in got["assets"])


def test_a_plain_value_error_from_the_fleet_walk_is_not_labelled_a_rate(classical, checked, monkeypatch):
    # No malformed network makes the walk raise a plain ValueError (the data readers catch their own), so a
    # real helper inside the real fleet_and_residual raises one: the handlers and the walk are the real ones.
    from services.adequacy import copt

    def shape_fault(*_a, **_k):
        raise ValueError("profile has shape (3,), expected (2,)")

    monkeypatch.setattr(copt, "_occurrence_profile", shape_fault)
    assert refused(checked, classical) == {"unsupported_or_unavailable_source"}


def test_every_ledger_refusals_list_matches_the_harness_refusals():
    import json
    import re
    from pathlib import Path

    from harness.copt_calculations import REFUSALS

    rows = [row for f in sorted(Path(__file__).parent.glob("assurance_acceptance/metric_ledger.d/copt-screening-*.json"))
            for rows in json.loads(f.read_text())["profiles"].values() for row in rows]
    assert rows
    for row in rows:
        listed = set(re.search(r"Refusals: (.*)$", row["validity"]).group(1).split(", "))
        assert listed == REFUSALS, (row["metric"], listed ^ REFUSALS)


def test_a_residual_that_does_not_reproduce_gives_no_figure(classical, checked, monkeypatch):
    from harness import copt_calculations

    real = copt_calculations._residual
    monkeypatch.setattr(copt_calculations, "_residual", lambda n, cfg: real(n, cfg) + 1.0)
    assert refused(checked, classical) == {"residual_mismatch"}


def test_a_residual_beyond_the_fleet_is_a_probability_of_one(baseline, checked):
    ctx = fleet(baseline[0], load=[1000.0, 100.0], wind=[0.0, 0.0])
    values = published(ctx, {"screening_lole": 3 * 1 + 3 * 0.28, "screening_eue": 3 * (1000 - 0.72 * 100 - 0.18 * 60
                                                                                       - 0.08 * 40) + 3 * 14,
                             "screening_lolp_max": 1.0})
    assert values["screening_lolp_max"] == 1.0


def test_a_capacity_a_fraction_off_the_grid_is_refused(classical, checked):
    classical.network.generators.at["thermal1", "p_nom"] = 60 + 5e-10
    assert refused(checked, classical) == {"copt_conventions_not_reproduced"}


def test_a_must_take_built_in_a_later_period_is_refused_by_name(baseline, checked):
    ctx = baseline[0]
    n = ctx.network
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2040], n.snapshots]))
    n.set_investment_periods([2030, 2040])
    fleet(ctx, load=[100.0] * 4, wind=[0.6] * 4)
    n.generators.at["windfarm", "build_year"] = 2040
    assert refused(checked, ctx) == {"copt_conventions_not_reproduced"}


def test_an_infinite_availability_is_refused_by_name(classical, checked):
    classical.network.generators_t.p_max_pu["windfarm"] = [float("inf"), 0.0]
    assert refused(checked, classical) == {"copt_inputs_not_finite"}


def test_a_missing_availability_is_refused_not_filled(classical, checked):
    # The engine reads a NaN availability as 0; the oracle does not share the fill.
    classical.network.generators_t.p_max_pu["windfarm"] = [float("nan"), 0.0]
    assert refused(checked, classical) == {"copt_inputs_not_finite"}


def test_a_missing_demand_is_refused_not_filled(classical, checked):
    classical.network.loads_t.p_set["L1"] = [float("nan"), 100.0]
    assert refused(checked, classical) == {"copt_inputs_not_finite"}


def test_a_20_gw_fleet_over_a_year_is_checked_well_inside_the_tool_timeout():
    import time

    import numpy as np

    from harness import copt_calculations

    units = [{"name": f"u{i}", "capacity_mw": 100, "q": 0.05} for i in range(200)]
    residual = [float(v) for v in np.linspace(15000.0, 20500.0, 8760)]
    raw = {"version": 1, "profile": PROFILE, "entity_id": "network", "index": [str(i) for i in range(8760)],
           "units": units, "weights": [1.0] * 8760, "engine_weights": [1.0] * 8760, "residual": residual,
           "engine_residual": residual, "engine": dict.fromkeys(copt_calculations.METRICS)}
    scope = {"version": 1, "profile": PROFILE, "entity_id": "network"}
    start = time.perf_counter()
    copt_calculations.calculate(raw, scope)
    assert time.perf_counter() - start < 5.0


def test_prefix_sums_match_the_direct_sum_hour_by_hour():
    import math

    import numpy as np

    from harness import copt_calculations

    p = copt_calculations.distribution([{"capacity_mw": 60, "q": 0.1}, {"capacity_mw": 40, "q": 0.2},
                                        {"capacity_mw": 7, "q": 0.3}])
    residual = [-5.0, 0.0, 0.5, 1.0, 40.0, 60.0, 60.0000000000001, 66.6, 107.0, 250.0]
    for r, (lolp, eue) in zip(residual, copt_calculations.hourly(p, residual)):
        k0 = min(int(math.ceil(r - 1e-12)), len(p)) if r > 0 else 0
        k = np.arange(k0)
        assert lolp == pytest.approx(min(math.fsum(p[:k0]), 1.0), rel=1e-12, abs=1e-15)
        assert eue == pytest.approx(math.fsum(p[:k0] * (r - k)), rel=1e-12, abs=1e-12)


def test_a_table_over_the_work_budget_is_refused_by_name(classical, checked, monkeypatch):
    from harness import copt_calculations

    # The hand table has 101 points and 2 units: 202 > 200.
    monkeypatch.setattr(copt_calculations, "COPT_WORK_BUDGET", 200)
    assert refused(checked, classical) == {"copt_table_too_large"}


def test_the_v2_card_writes_the_figures_and_units_out(classical, checked):
    """AA 28, UX (32): copt-screening/2 prints the ruled names and no raw unit word."""
    values = published(classical, {"screening_lole": 1.68, "screening_eue": 58.8, "screening_lolp_max": 0.28})
    scope = {"version": 1, "profile": "copt-screening/2", "project_id": classical.project_uuid,
             "entity_id": "network", "retain": False}
    frames = checked.run(NumericalProvider(values), message="Check the COPT.", checked_scope=scope)
    assert answered(checked, frames) == values
    lines = public_text(frames).splitlines()

    def printed(label, unit):
        return any(line.startswith(label + ": ") and line.endswith(f" {unit}.") for line in lines)

    assert printed("Screening expected shortfall over the modelled horizon (COPT)", "h")
    assert printed("Screening expected unserved energy over the modelled horizon (COPT)", "MWh")
    assert printed("Highest hourly loss-of-load probability (COPT)", "(scale 0 to 1)")
    assert not any(line.startswith("Screening EUE") or line.endswith(" probability.") for line in lines)


def behind_a_link(ctx, *, grid_rate=None, link_rate=0.25):
    """The hand fleet with a 20 MW link to a 500 MW supply."""
    n = ctx.network
    n.add("Bus", "grid", carrier=n.buses.at["B1", "carrier"])
    n.add("Carrier", "supply")
    n.add("Generator", "far", bus="grid", carrier="supply", p_nom=500)
    if grid_rate is not None:
        n.generators.loc["far", ["outage_rate_value", "mttr_hours"]] = [grid_rate, 10.0]
    n.add("Link", "tie", bus0="grid", bus1="B1", p_nom=20)
    n.links.loc["tie", ["eh_role", "outage_rate_value", "mttr_hours"]] = ["grid_import", link_rate, 10.0]
    return ctx


def test_the_grid_counts_up_to_its_link(classical, checked):
    """E7-02. 70 MW short with 60 or less and the tie down, 40 + 20, or less; 100 MW short with 80 or less."""
    behind_a_link(classical)
    p, q = 0.75, 0.25
    lolp = [0.18 * q + 0.08 + 0.02, 0.28]
    eue = [0.18 * q * 10 + 0.08 * (p * 10 + q * 30) + 0.02 * (p * 50 + q * 70),
           0.18 * (p * 20 + q * 40) + 0.08 * (p * 40 + q * 60) + 0.02 * (p * 80 + q * 100)]
    values = published(classical, {"screening_lole": 3 * sum(lolp), "screening_eue": 3 * sum(eue),
                                   "screening_lolp_max": max(lolp)})
    assert engine()["lole_hours"] == pytest.approx(values["screening_lole"])
    frames = ask(checked, classical, values)
    assert answered(checked, frames) == values
    assert "The grid counts only through “tie”, up to 20 MW and with the link's own outages." in public_text(frames)


def test_a_link_that_never_fails_lowers_what_the_check_has_to_meet(classical, checked):
    """50 MW short with 40 or less, 80 MW short with 60 or less: 100 - 30 and 100 MW, less the 20 MW of the tie."""
    behind_a_link(classical, link_rate=None)
    lolp = [0.08 + 0.02, 0.18 + 0.08 + 0.02]
    eue = [0.08 * 10 + 0.02 * 50, 0.18 * 20 + 0.08 * 40 + 0.02 * 80]
    values = published(classical, {"screening_lole": 3 * sum(lolp), "screening_eue": 3 * sum(eue),
                                   "screening_lolp_max": max(lolp)})
    assert engine()["lole_hours"] == pytest.approx(values["screening_lole"])
    assert answered(checked, ask(checked, classical, values)) == values


def test_a_sampled_grid_is_not_recalculated_and_the_apps_figure_is_given(classical, checked):
    behind_a_link(classical, grid_rate=0.1)
    frames = ask(checked, classical, {})
    assert set(reasons(frames).values()) == {"copt_grid_sampled"}
    said = detail(frames)
    assert "does not recalculate" in said["why"]
    assert said["app_figures"]["screening_lole_h"] == engine()["lole_hours"]
