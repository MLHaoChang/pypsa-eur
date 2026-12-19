# ruff: noqa: F811  (the `site` fixture is imported, then named as a test argument)
"""Dispatch digest save round trip (dispatch-digest-save-roundtrip 01).

A save then reload changes the result tables' bytes with no change to the
solve: an output column equal to its PyPSA default throughout is left out of
the file, and a −0.0 reloads as +0.0. The digest's newest recipe hashes the
tables as a save writes them, so a reopened project's investment case reads
current. A digest stored under the first recipe (the bytes as they were) still
matches the network it was taken from (GK B, as FP-OLD-1 does for the input
fingerprint).
"""

from __future__ import annotations

import pandas as pd
import pypsa
import pytest

from services.dispatch_status import dispatch_digest
from tests.test_project_flow import site  # noqa: F401

# `dispatch_digest(_network())` under the first recipe, computed on master
# ebb518b2 before the recipe list existed. Never recompute it: it stands for
# the digests stored IC reports carry.
V1_DIGEST = "d459327687aba3cd82333cd6ecb323a5"
# The same network under the newest recipe (`as_saved`). A change to that
# recipe must be a new recipe in front of it, never an edit: this pin fails.
V2_DIGEST = "c015846ad46d349debbdbfdad7bb8e2c"


def _network() -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=3, freq="h"))
    n.add("Bus", "b")
    n.add("Generator", ["g1", "g2"], bus="b", p_nom=10, carrier="gas")
    n.add("StorageUnit", "idle", bus="b", p_nom=5, carrier="battery")
    n.add("Load", "l", bus="b", p_set=4)
    n.generators_t.p = pd.DataFrame(
        {"g1": [4.0, -0.0, 4.0], "g2": [0.0, 4.0, -0.0]}, index=n.snapshots
    )
    n.storage_units_t.p = pd.DataFrame({"idle": [0.0, 0.0, 0.0]}, index=n.snapshots)
    n.loads_t.p = pd.DataFrame({"l": [4.0, 4.0, 4.0]}, index=n.snapshots)
    n.buses_t.marginal_price = pd.DataFrame(
        {"b": [50.0, -0.0, 50.0]}, index=n.snapshots
    )
    n.generators["p_nom_opt"] = [10.0, 10.0]
    n._objective = 123.5
    return n


def _copy(n: pypsa.Network) -> pypsa.Network:
    m = n.copy()
    m._objective = n.objective
    return m


def _signed_zeros_read_back(m: pypsa.Network) -> None:
    m.generators_t.p = m.generators_t.p + 0.0
    m.buses_t.marginal_price = m.buses_t.marginal_price + 0.0


def _idle_column_left_out(m: pypsa.Network) -> None:
    m.storage_units_t.p = m.storage_units_t.p.drop(columns=["idle"])


@pytest.mark.parametrize(
    "save",
    [
        pytest.param([_signed_zeros_read_back], id="minus-zero-only"),
        pytest.param([_idle_column_left_out], id="all-default-column-only"),
        pytest.param([_signed_zeros_read_back, _idle_column_left_out], id="both"),
    ],
)
def test_a_reloaded_copy_has_the_same_digest(save):
    n = _network()
    m = _copy(n)
    for step in save:
        step(m)
    assert dispatch_digest(m) == dispatch_digest(n) == V2_DIGEST
    assert (
        str(n.generators_t.p.iloc[1, 0]) == "-0.0"
    )  # the live table is left as it was


def test_the_digest_follows_what_the_exporter_writes(tmp_path):
    """A real save and reload: the idle unit's column and an all-NaN state of
    charge (a NaN default) come back missing, and the digest is unchanged."""
    n = _network()
    n.storage_units_t.state_of_charge = pd.DataFrame(
        {"idle": [float("nan")] * 3}, index=n.snapshots
    )
    path = tmp_path / "n.nc"
    n.export_to_netcdf(path)
    m = pypsa.Network(path)
    m._objective = n.objective
    assert "idle" not in m.storage_units_t.p.columns
    assert "idle" not in m.storage_units_t.state_of_charge.columns
    assert dispatch_digest(m) == dispatch_digest(n)


def test_a_digest_stored_under_the_first_recipe_still_matches():
    n = _network()
    assert dispatch_digest(n) != V1_DIGEST  # the newest recipe is another hash
    assert dispatch_digest(n, recorded=V1_DIGEST) == V1_DIGEST


def test_a_recorded_digest_matching_no_recipe_reads_the_newest():
    n = _network()
    assert dispatch_digest(n, recorded="0" * 32) == dispatch_digest(n)
    assert dispatch_digest(n, recorded=None) == dispatch_digest(n)


@pytest.mark.parametrize(
    "edit",
    [
        lambda m: m.generators_t.p.iloc.__setitem__((1, 1), 3.0),
        # All-default on one side, a value on the other.
        lambda m: m.storage_units_t.p.iloc.__setitem__((0, 0), 1.0),
        lambda m: m.storage_units_t.p.iloc.__setitem__((1, 0), -0.0001),
        lambda m: m.buses_t.marginal_price.iloc.__setitem__((0, 0), 51.0),
        lambda m: m.generators.loc.__setitem__(("g1", "p_nom_opt"), 9.0),
        lambda m: setattr(m, "_objective", 124.0),
        # A unit that ran is never dropped, though another one's column is gone.
        lambda m: setattr(m.generators_t, "p", m.generators_t.p.drop(columns=["g1"])),
    ],
)
def test_a_changed_solve_changes_the_digest_under_every_recipe(edit):
    n = _network()
    m = _copy(n)
    edit(m)
    assert dispatch_digest(m) != dispatch_digest(n)
    assert dispatch_digest(m, recorded=V1_DIGEST) != V1_DIGEST
    assert dispatch_digest(m, recorded=dispatch_digest(n)) != dispatch_digest(n)


@pytest.mark.live_solve
def test_a_reopened_data_centre_reads_its_investment_case_current(client, site):
    from tests.test_ic_sensitivity_e2e import _run_case, _solve

    name = "dc_digest_roundtrip"
    r = client.post("/api/projects/from_template/eh_datacenter", params={"name": name})
    assert r.status_code == 200, r.text
    assert client.post(f"/api/projects/{name}").status_code == 200
    _solve(client)
    _run_case(client)
    live = client.get("/api/results/investment_case").json()["report"]
    assert live["stale"] is False, live
    assert (
        client.post(f"/api/projects/{name}", params={"force": True}).status_code == 200
    )
    # A new session: another project takes the context, then this one loads from disk.
    other = pypsa.Network()
    other.add("Bus", "x")
    site(other, name=f"{name}_other")
    assert client.get(f"/api/projects/{name}").status_code == 200

    report = client.get("/api/results/investment_case").json()["report"]
    assert report["stale"] is False, report
    assert report["current_hash"] == live["current_hash"]


# ── the call sites pass the digest the stored report recorded (GK B condition 6) ──

_REPORT = {
    "sections": {
        "project": {"payload": {"provenance": {"inputs": {"dispatch": "recorded-v1"}}}}
    }
}


@pytest.fixture
def seen(monkeypatch):
    """Every `recorded` the results router hands `dispatch_digest`."""
    from services import dispatch_status

    calls: list = []
    real = dispatch_status.dispatch_digest

    def spy(n, result_df=None, *, recorded=None):
        calls.append(recorded)
        return real(n, result_df, recorded=recorded)

    monkeypatch.setattr(dispatch_status, "dispatch_digest", spy)
    return calls


def test_the_current_case_key_keeps_the_stored_reports_digest(
    client, site, seen, monkeypatch
):
    from routers import results as R

    site()
    monkeypatch.setitem(R._state, "investment_case_report", _REPORT)
    current, why = R._ic_current_assumptions()
    assert why is None and current is not None
    assert seen == ["recorded-v1"]


def test_a_workbook_scenarios_case_key_keeps_its_stored_reports_digest(
    client, site, seen, monkeypatch
):
    from types import SimpleNamespace

    from routers import results as R
    from services.pypsa_service import PyPSAService
    from services.results_workbook import scenarios

    site()
    got: dict = {}
    monkeypatch.setattr(
        scenarios, "gather_scenarios", lambda pid, basis, **kw: got.update(kw) or []
    )
    monkeypatch.setattr(
        scenarios, "gather_experiments", lambda pid, basis, rows, **kw: rows
    )
    n = PyPSAService.get_network()
    ctx = PyPSAService.get_active_context()
    if not getattr(ctx, "project_uuid", None):
        monkeypatch.setattr(ctx, "project_uuid", "dd-rt-01", raising=False)
    R._workbook_scenarios(R._state["solver_config"], n, {"results_current": True})
    run_ctx = SimpleNamespace(
        network=n,
        solver_state={
            "solver_config": R._state["solver_config"],
            "investment_case_report": _REPORT,
        },
    )
    current, why = got["ic_key"](run_ctx, None)
    assert why is None and current is not None
    assert seen == ["recorded-v1"]


# ── what the mutant run left alive (GK B condition 6) ──


def test_int_typed_and_signed_zero_columns_hash_as_their_float_values():
    n = _network()
    m = _copy(n)
    m.loads_t.p = m.loads_t.p.astype(int)  # 4 → 4.0 on a reload
    m.generators["p_nom_opt"] = [10, 10]
    n.generators.loc["g2", "p_nom_opt"] = -0.0
    m.generators.loc["g2", "p_nom_opt"] = 0
    assert dispatch_digest(m) == dispatch_digest(n)


def test_the_first_recipe_keeps_a_negative_zero_objective_apart():
    """The first recipe is master's bytes: a −0.0 objective hashed as '-0.0'."""
    from services.dispatch_status import _digest

    n, m = _network(), _network()
    n._objective, m._objective = -0.0, 0.0
    assert _digest(n, None, "bytes") != _digest(m, None, "bytes")
    assert dispatch_digest(n) == dispatch_digest(m)


@pytest.mark.parametrize(
    "stored",
    [
        None,
        {},
        {"sections": None},
        {"sections": {"project": None}},
        {"sections": {"project": {"payload": None}}},
        {"sections": {"project": {"payload": {"provenance": None}}}},
        {"sections": {"project": {"payload": {"provenance": {"inputs": None}}}}},
        {
            "sections": {
                "project": {"payload": {"provenance": {"inputs": {"dispatch": 3}}}}
            }
        },
        "not a report",
    ],
)
def test_a_report_without_a_recorded_digest_records_none(stored):
    from services.finance.investment_case_runner import recorded_dispatch

    assert recorded_dispatch(stored) is None


def test_a_report_model_records_its_digest():
    from types import SimpleNamespace

    from services.finance.investment_case_runner import recorded_dispatch

    model = SimpleNamespace(model_dump=lambda mode=None: _REPORT)
    assert recorded_dispatch(model) == "recorded-v1"
    assert recorded_dispatch(_REPORT) == "recorded-v1"


def test_an_attribute_without_a_default_is_compared_as_it_is():
    from services.dispatch_status import output_default
    from services.ic_sensitivity import _as_saved

    n = _network()
    assert output_default(n, "generators_t", "no_such_attr") is None
    a = pd.DataFrame({"g1": [1.0]})
    b = pd.DataFrame({"g2": [1.0]})
    assert _as_saved(n, n, "generators_t", "no_such_attr", a, b) == (a, b)


# ── a stored report that records no digest (a refused case keeps no provenance) ──


def _key_under_the_first_recipe(R, monkeypatch):
    """The key master computed: its dispatch part is the first recipe's digest. The site's network
    carries an objective, so it reads as solved (an unsolved one keeps the first recipe)."""
    from services import dispatch_status
    from services.pypsa_service import PyPSAService

    monkeypatch.setattr(PyPSAService.get_network(), "_objective", 1.0, raising=False)

    monkeypatch.setitem(R._state, "investment_case_report", None)
    real = dispatch_status.dispatch_digest
    with monkeypatch.context() as m:
        m.setattr(
            dispatch_status,
            "dispatch_digest",
            lambda n, result_df=None, *, recorded=None: next(
                dispatch_status.older_digests(n, result_df)
            ),
        )
        old, _ = R._ic_current_assumptions()
    assert dispatch_status.dispatch_digest is real
    new, _ = R._ic_current_assumptions()
    assert old[0] != new[0]
    return old, new


def test_a_refused_case_keyed_under_the_first_recipe_reads_current(
    client, site, monkeypatch
):
    from routers import results as R

    site()
    old, _new = _key_under_the_first_recipe(R, monkeypatch)
    monkeypatch.setitem(
        R._state, "investment_case_report", {"assumptions_hash": old[0]}
    )
    current, why = R._ic_current_assumptions()
    assert why is None and current == old


def test_a_refused_case_under_no_recipe_reads_the_newest_key(client, site, monkeypatch):
    from routers import results as R

    site()
    _old, new = _key_under_the_first_recipe(R, monkeypatch)
    for stored in ({"assumptions_hash": "0" * 32}, {"assumptions_hash": None}, {}):
        monkeypatch.setitem(R._state, "investment_case_report", stored)
        current, why = R._ic_current_assumptions()
        assert why is None and current[0] == new[0]


def test_a_report_keyed_under_the_newest_recipe_never_tries_the_older(
    client, site, monkeypatch
):
    from routers import results as R
    from services import dispatch_status

    site()
    _old, new = _key_under_the_first_recipe(R, monkeypatch)
    tried: list = []
    real = dispatch_status.older_digests
    monkeypatch.setattr(
        dispatch_status,
        "older_digests",
        lambda *a, **k: tried.append(a) or real(*a, **k),
    )
    monkeypatch.setitem(
        R._state, "investment_case_report", {"assumptions_hash": new[0]}
    )
    current, why = R._ic_current_assumptions()
    assert why is None and current == new
    assert tried == []


def test_a_refused_case_keyed_under_the_first_recipe_reads_stale_once_the_dispatch_moves(
    client, site, monkeypatch
):
    from routers import results as R
    from services.pypsa_service import PyPSAService

    site()
    old, _new = _key_under_the_first_recipe(R, monkeypatch)
    monkeypatch.setitem(
        R._state, "investment_case_report", {"assumptions_hash": old[0]}
    )
    n = PyPSAService.get_network()
    p = n.generators_t.p
    monkeypatch.setattr(
        n.generators_t,
        "p",
        pd.DataFrame({"moved": [1.0] * len(n.snapshots)}, index=n.snapshots)
        if p.empty
        else p + 1.0,
    )
    current, why = R._ic_current_assumptions()
    assert why is None and current[0] != old[0]


def test_an_unsolved_network_keeps_the_first_recipe():
    """No objective and every table empty: a save changes nothing, so the digest is the first
    recipe's, as every unsolved project's and template's key already was (GK B (107))."""
    from services.dispatch_status import DIGEST_RECIPES, _digest

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=3, freq="h"))
    n.add("Bus", "b")
    n.add("Generator", "g", bus="b", p_nom=1)
    assert dispatch_digest(n) == _digest(n, None, DIGEST_RECIPES[-1])
    assert dispatch_digest(n) != _digest(n, None, DIGEST_RECIPES[0])
    n.generators_t.p = pd.DataFrame({"g": [0.0, 1.0, 0.0]}, index=n.snapshots)
    assert dispatch_digest(n) == _digest(n, None, DIGEST_RECIPES[0])  # a table: solved


def test_an_objective_without_tables_reads_as_solved():
    from services.dispatch_status import DIGEST_RECIPES, _digest

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=3, freq="h"))
    n.add("Bus", "b")
    n._objective = 5.0
    assert dispatch_digest(n) == _digest(n, None, DIGEST_RECIPES[0])
    assert dispatch_digest(n) != _digest(n, None, DIGEST_RECIPES[-1])


def test_all_default_tables_without_an_objective_keep_their_digest_through_a_save(
    tmp_path,
):
    """An all-zero `p` and an all-NaN state of charge reload as no columns: in memory and after a
    real save and reopen the network reads unsolved, so both give the same digest (GK B (107))."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=3, freq="h"))
    n.add("Bus", "b")
    n.add("Generator", "g", bus="b", p_nom=1)
    n.add("StorageUnit", "s", bus="b", p_nom=1)
    n.generators_t.p = pd.DataFrame({"g": [0.0, -0.0, 0.0]}, index=n.snapshots)
    n.storage_units_t.state_of_charge = pd.DataFrame(
        {"s": [float("nan")] * 3}, index=n.snapshots
    )
    assert n.objective is None
    path = tmp_path / "n.nc"
    n.export_to_netcdf(path)
    m = pypsa.Network(path)
    assert m.objective is None and "g" not in m.generators_t.p.columns
    assert dispatch_digest(m) == dispatch_digest(n)


def test_a_state_of_charge_a_nan_default_drops_only_when_all_nan():
    n = _network()
    n.storage_units_t.state_of_charge = pd.DataFrame(
        {"idle": [float("nan")] * 3}, index=n.snapshots
    )
    m = _copy(n)
    m.storage_units_t.state_of_charge = pd.DataFrame(
        {"idle": [1.0, float("nan"), float("nan")]}, index=n.snapshots
    )
    assert dispatch_digest(m) != dispatch_digest(n)


def test_a_real_refused_report_keyed_under_the_first_recipe_reads_current(
    client, site, monkeypatch
):
    from routers import results as R
    from services.finance.report import refused_finance_report

    site()
    old, _new = _key_under_the_first_recipe(R, monkeypatch)
    report = refused_finance_report(
        "refused_for_test", "a case the engine refused", assumptions_hash=old[0]
    ).model_dump(mode="json")
    monkeypatch.setitem(R._state, "investment_case_report", report)
    current, why = R._ic_current_assumptions()
    assert why is None and current == old
