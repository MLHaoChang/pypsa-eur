# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""DC chain 46b: the project's power-quality check as the app reads it
(``services.study_chain.pq_view``) and its route."""

from __future__ import annotations

import os
import threading
import time
from types import SimpleNamespace

import pandas as pd
import pypsa
import json

import pytest

from models.load_smoothing import SmoothingSettings
from services import dc_hires_load as H
from services import study_chain
from services.adequacy import grid_readiness as G
from services.solver import load_smoothing_view as V
from services.study_chain import basis as B
from services.study_chain import pq_check as Q
from services.study_chain import pq_view as P
from tests.test_load_smoothing_store import HS, _spec

SK, VN, XR, IMPORT_MW = 2000.0, 132.0, 5.0, 60.0


def _network(sk=SK, with_import=True) -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2028-01-01", periods=24, freq="h"))
    n.add("Bus", "grid", v_nom=VN)
    n.add("Bus", "site", v_nom=VN)
    n.buses["eh_poc"] = [True, False]
    n.buses["eh_sk_mva"] = [sk, float("nan")]
    if with_import:
        n.add("Link", "import", bus0="grid", bus1="site", p_nom=IMPORT_MW, carrier="AC")
        n.links["eh_role"] = ["import"]
    return n


@pytest.fixture(scope="module")
def run():
    return H.generate_windows(_spec(), HS)


@pytest.fixture
def project(tmp_path, run, monkeypatch):
    H.store_windows(tmp_path, run)
    monkeypatch.setattr(V, "project_spec", lambda d: _spec())
    monkeypatch.setattr(
        V.dc_hires_settings,
        "project_settings",
        lambda d: (HS, SmoothingSettings()),
    )
    monkeypatch.setattr("services.project_settings.poc_xr", lambda d: XR)
    return tmp_path


def _rows(result):
    return {r["id"]: r for r in result["rows"]}


def _snapshot(root):
    return {
        p: os.stat(os.path.join(dp, p)).st_mtime_ns
        for dp, _, fs in os.walk(root)
        for p in fs
    }


def test_the_template_project_gets_a_verdict_without_input_and_nothing_is_written(
    project,
):
    before = _snapshot(project)
    out = P.build(project, _network(), None)
    assert out["windows_state"] == P.WINDOWS_CURRENT
    assert out["verdict"] in {"pass", "fail", "incomplete"}
    assert out["worst"] is not None and out["worst"]["id"] in _rows(out)
    assert {e["unit"] for e in out["emissions"]} == {
        "ups_rectifiers",
        "cooling_drives",
        "auxiliary",
    }
    assert out["flicker"], "the stored 06 windows are judged"
    assert _snapshot(project) == before


def test_it_is_the_check_on_the_projects_own_inputs(project, run):
    n = _network()
    want = Q.check(
        Q.template_emission_set(_spec(), HS.aux_share),
        run.windows,
        B.default_basis(None, None),
        {
            "sk_mva": SK,
            "vn_kv": VN,
            "xr": XR,
            "i_l_mva": IMPORT_MW,
            "i_l_source": P.IL_IMPORT_PROXY,
        },
        tan_phi_swing=_spec().ai_workload.tan_phi_swing,
    )
    got = P.build(project, n, None)
    assert got["verdict"] == want["verdict"]
    assert got["worst"] == want["worst"]
    assert got["fingerprint"] == want["fingerprint"]


def test_the_poc_is_read_from_the_network_and_the_project(project):
    poc = P.poc_inputs(project, _network())
    assert poc == {
        "sk_mva": SK,
        "vn_kv": VN,
        "xr": XR,
        "i_l_mva": IMPORT_MW,
        "i_l_source": P.IL_IMPORT_PROXY,
    }


def test_a_missing_poc_value_is_left_out_so_the_check_lists_it(project, monkeypatch):
    monkeypatch.setattr("services.project_settings.poc_xr", lambda d: None)
    poc = P.poc_inputs(project, _network(with_import=False))
    assert "xr" not in poc and "i_l_mva" not in poc
    assert "pq:xr" in {
        g["key"]
        for g in P.build(project, _network(with_import=False), None)["data_gaps"]
    }


def test_no_network_is_no_sk_and_never_a_pass(project):
    out = P.build(project, None, None)
    assert out["verdict"] == "incomplete"
    assert "pq:sk_mva" in {g["key"] for g in out["data_gaps"]}


def test_stale_windows_are_not_regenerated_and_the_verdict_is_incomplete(
    project, monkeypatch
):
    other = HS.model_copy(update={"seed": HS.seed + 1})
    monkeypatch.setattr(
        V.dc_hires_settings, "project_settings", lambda d: (other, SmoothingSettings())
    )
    before = _snapshot(project)
    out = P.build(project, _network(), None)
    assert out["windows_state"] == P.WINDOWS_STALE
    assert out["flicker"] is None
    assert "pq:windows" in {g["key"] for g in out["data_gaps"]}
    assert out["verdict"] != "pass"
    assert _snapshot(project) == before


def test_no_windows_ever_generated_reads_none(tmp_path, monkeypatch):
    monkeypatch.setattr(V, "project_spec", lambda d: _spec())
    monkeypatch.setattr(
        V.dc_hires_settings, "project_settings", lambda d: (HS, SmoothingSettings())
    )
    out = P.build(tmp_path, _network(), None)
    assert out["windows_state"] == P.WINDOWS_NONE
    assert out["verdict"] != "pass"


def test_a_limit_tightened_in_the_stored_basis_flips_the_verdict(project):
    base = P.build(project, _network(), None)
    thd = _rows(base)["thd"]
    assert thd["verdict"] == "pass"
    view = study_chain.study_basis(project)
    study_chain.store_basis(
        project,
        B.override(view["basis"], "thd", round(thd["value"] * 0.9, 6), "test: tighter"),
    )
    tight = P.build(project, _network(), None)
    assert _rows(tight)["thd"]["verdict"] == "fail"
    assert tight["verdict"] == "fail"
    assert tight["fingerprint"] != base["fingerprint"]


def test_a_project_without_a_dc_load_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(V, "project_spec", lambda d: None)
    with pytest.raises(P.NotADataCentre):
        P.build(tmp_path, _network(), None)


def test_unreadable_settings_are_refused(project, monkeypatch):
    monkeypatch.setattr(V.dc_hires_settings, "project_settings", lambda d: None)
    with pytest.raises(P.SettingsUnreadable):
        P.build(project, _network(), None)


def test_an_unreadable_basis_is_refused(project, monkeypatch):
    monkeypatch.setattr(
        study_chain, "study_basis", lambda d: {"basis": None, "problem": "bad basis"}
    )
    with pytest.raises(P.BasisUnreadable, match="bad basis"):
        P.build(project, _network(), None)


# --- the route ----------------------------------------------------------------------------


def _open(monkeypatch, network="net"):
    monkeypatch.setattr(
        study_chain, "_resident", lambda name, key: SimpleNamespace(network=network)
    )
    monkeypatch.setattr(study_chain, "_quiet", lambda ctx: 0)
    monkeypatch.setattr(
        "services.profile_gen.apply.commercial_timezone", lambda ctx: "Europe/Berlin"
    )


def _url(api_project):
    return f"/api/projects/{api_project('pq_route')}/study-chain/power-quality"


def test_the_route_serves_the_view_on_the_open_network(
    client, api_project, monkeypatch
):
    seen = []
    _open(monkeypatch)
    monkeypatch.setattr(
        P, "build", lambda d, n, tz: seen.append((n, tz)) or {"verdict": "pass"}
    )
    r = client.get(_url(api_project))
    assert r.status_code == 200 and r.json() == {"verdict": "pass"}
    assert seen == [("net", "Europe/Berlin")]


def test_a_project_that_is_not_open_is_409(client, api_project, monkeypatch):
    monkeypatch.setattr(study_chain, "_resident", lambda name, key: None)
    r = client.get(_url(api_project))
    assert r.status_code == 409
    assert r.json()["detail"]["error_kind"] == "project_not_open"


@pytest.mark.parametrize(
    "exc, kind",
    [
        (P.NotADataCentre("x"), "pq_not_dc"),
        (P.DataCentreNotKnown("x"), "pq_dc_not_known"),
        (P.SettingsUnreadable("x"), "pq_settings_unreadable"),
        (P.BasisUnreadable("x"), "study_basis_unreadable"),
        (Q.PqCheckError("x"), "pq_check_refused"),
    ],
)
def test_a_refusal_carries_its_error_kind(client, api_project, monkeypatch, exc, kind):
    _open(monkeypatch)

    def boom(*a):
        raise exc

    monkeypatch.setattr(P, "build", boom)
    r = client.get(_url(api_project))
    assert r.status_code == 409
    assert r.json()["detail"] == {"error_kind": kind, "message": "x", "field": None}


def test_a_cooling_plant_it_cannot_read_is_refused_by_name(
    client, api_project, monkeypatch
):
    from services.dc_cooling_plant import CoolingPlantUnreadable

    _open(monkeypatch)

    def boom(*a):
        raise CoolingPlantUnreadable("dc_load.cooling: unreadable", "dc_load.cooling")

    monkeypatch.setattr(P, "build", boom)
    r = client.get(_url(api_project))
    assert r.json()["detail"]["error_kind"] == "cooling_plant_unreadable"


def test_a_write_in_flight_is_network_busy(client, api_project, monkeypatch):
    _open(monkeypatch)
    monkeypatch.setattr(study_chain, "_quiet", lambda ctx: None)
    r = client.get(_url(api_project))
    assert r.status_code == 409
    assert r.json()["detail"]["error_kind"] == "network_busy"


def test_another_org_gets_404(api_project, other_org_client):
    assert other_org_client.get(_url(api_project)).status_code == 404


def test_a_cooling_plant_the_digest_cannot_read_is_refused_not_read_as_stale(
    project, monkeypatch
):
    from services.dc_cooling_plant import CoolingPlantUnreadable

    def boom(*a, **k):
        raise CoolingPlantUnreadable("dc_load.cooling: unreadable", "dc_load.cooling")

    monkeypatch.setattr(H, "inputs_digest", boom)
    with pytest.raises(CoolingPlantUnreadable):
        P.build(project, _network(), None)


def test_an_unreadable_basis_without_a_problem_still_says_why(project, monkeypatch):
    monkeypatch.setattr(
        study_chain, "study_basis", lambda d: {"basis": None, "problem": None}
    )
    with pytest.raises(P.BasisUnreadable, match="the study basis cannot be read"):
        P.build(project, _network(), None)


# --- GK A (56) P1–P5 -----------------------------------------------------------------------


def test_the_answer_is_a_live_read_never_a_judged_criterion(project):
    out = P.build(project, _network(), None)
    assert set(out) == P.KEYS
    assert out["recorded"] is False
    assert "criteria_judged" not in out


def test_the_poc_matches_the_scorecards_own_reading(project):
    n = _network()
    inp = G._Inputs(project, n, None, None, None, False)
    poc = P.poc_inputs(project, n)
    assert poc["sk_mva"] == G._poc_sk_mva(n)
    assert poc["vn_kv"] == G._poc_vn_kv(n)
    assert poc["xr"] == inp.poc_xr
    assert poc["i_l_mva"] == inp.connection_mw


def test_import_capacity_as_i_l_is_named_as_the_optimistic_proxy(project):
    tdd = _rows(P.build(project, _network(), None))["tdd"]
    assert P.IL_IMPORT_PROXY in tdd["source"]


def test_without_an_import_the_checks_own_i_l_fallback_shows(project):
    out = P.build(project, _network(with_import=False), None)
    assert P.IL_IMPORT_PROXY not in _rows(out)["tdd"]["source"]
    assert out["poc"]["i_l_source"] != P.IL_IMPORT_PROXY
    assert "pq:i_l" in {g["key"] for g in out["data_gaps"]}


def test_the_template_is_indicative_and_supplied_spectra_are_not(project, run):
    out = P.build(project, _network(), None)
    assert out["indicative"] is True and out["demo_units"] == 2
    assert out["verdict"] in {"pass", "fail", "incomplete"}
    own = [
        dict(e, harmonic_spectrum="5: 1.0, 7: 0.5")
        for e in Q.template_emission_set(_spec(), HS.aux_share)
    ]
    poc = P.poc_inputs(project, _network())
    supplied = P.live(
        Q.check(own, run.windows, B.default_basis(None, None), poc), "current"
    )
    assert supplied["indicative"] is False and supplied["demo_units"] == 0


@pytest.mark.parametrize(
    "moved",
    [
        lambda: (_spec(it_mw=41.0), HS, None),
        lambda: (_spec(), HS.model_copy(update={"seed": HS.seed + 1}), None),
        lambda: (_spec(), HS, "Europe/Berlin"),
    ],
    ids=["spec", "settings", "timezone"],
)
def test_any_input_of_the_windows_digest_moved_reads_stale(project, monkeypatch, moved):
    spec, load, tz = moved()
    monkeypatch.setattr(V, "project_spec", lambda d: spec)
    monkeypatch.setattr(
        V.dc_hires_settings, "project_settings", lambda d: (load, SmoothingSettings())
    )
    out = P.build(project, _network(), tz)
    assert out["windows_state"] == P.WINDOWS_STALE
    assert out["flicker"] is None and out["verdict"] != "pass"


def test_a_basis_change_outside_power_quality_leaves_the_verdict(project):
    base = P.build(project, _network(), None)
    view = study_chain.study_basis(project)
    crit = view["basis"]["criteria"]["voltage_band"]
    study_chain.store_basis(
        project, B.override(view["basis"], "voltage_band", crit["value"], "test: user")
    )
    assert study_chain.study_basis(project)["overridden"]
    after = P.build(project, _network(), None)
    assert after["verdict"] == base["verdict"]
    assert after["worst"] == base["worst"]
    assert after["fingerprint"] == base["fingerprint"]


def test_the_route_takes_no_project_lock(client, api_project, monkeypatch, project):
    from services.pypsa_service import PyPSAService

    class NoLock:
        def __enter__(self):
            raise AssertionError("the read took a lock")

        def __exit__(self, *a):
            return False

        acquire = __enter__

    _open(monkeypatch, network=_network())
    monkeypatch.setattr(PyPSAService, "get_lock", classmethod(lambda cls: NoLock()))
    real = P.build
    monkeypatch.setattr(P, "build", lambda d, n, tz: real(project, n, None))
    before = _snapshot(project)
    r = client.get(_url(api_project))
    assert r.status_code == 200, r.text
    assert set(r.json()) == P.KEYS
    assert _snapshot(project) == before


def test_a_gap_names_its_unit_by_label_and_keeps_the_id_in_its_key(project):
    gaps = {g["key"]: g for g in P.build(project, _network(), None)["data_gaps"]}
    g = gaps["pq:spectrum:ups_rectifiers"]
    assert "ups_rectifiers" not in g["label"]
    assert "UPS rectifiers" in g["label"]
    cooling = gaps["pq:spectrum:cooling_drives"]["label"]
    assert cooling == "Harmonic spectrum of cooling drives", cooling


def test_a_digest_that_cannot_be_formed_reads_stale(project, monkeypatch):
    def bad(*a, **k):
        raise ValueError("unreadable input")

    monkeypatch.setattr(H, "inputs_digest", bad)
    out = P.build(project, _network(), None)
    assert out["windows_state"] == P.WINDOWS_STALE
    assert out["verdict"] != "pass"


# ── 46c: spectra already on the network ──────────────────────────────────────


def _dc_network(it=None, cooling=None, it_source=None) -> pypsa.Network:
    """The test network with the template's DC Loads, ``harmonic_spectrum``
    and ``harmonic_source`` as given (None leaves the attribute unset)."""
    n = _network()
    n.add("Load", ["it_load", "cooling"], bus="site")
    n.loads["harmonic_spectrum"] = [it, cooling]
    n.loads["harmonic_source"] = [it_source, None]
    return n


def _emission(out, unit):
    return next(e for e in out["emissions"] if e["unit"] == unit)


def _gap_keys(out):
    return {g["key"] for g in out["data_gaps"]}


def test_a_spectrum_on_the_network_load_replaces_the_demo_spectrum(project):
    out = P.build(project, _dc_network(it="5: 3, 7: 2"), None)
    ups = _emission(out, "ups_rectifiers")
    assert ups["spectrum_source"] == "vendor"
    assert "network Load it_load" in ups["source"]
    assert "pq:spectrum:ups_rectifiers" not in _gap_keys(out)
    # the cooling drives still rest on the demo shape
    assert "pq:spectrum:cooling_drives" in _gap_keys(out)
    assert out["demo_units"] == 1 and out["indicative"] is True


def test_both_network_spectra_make_the_verdict_not_indicative(project):
    out = P.build(project, _dc_network(it="5: 3", cooling="5: 4, 7: 3"), None)
    assert out["demo_units"] == 0 and out["indicative"] is False
    assert _emission(out, "cooling_drives")["spectrum_source"] == "vendor"


def test_a_network_spectrum_moves_the_fingerprint(project):
    a = P.build(project, _dc_network(it="5: 3"), None)
    b = P.build(project, _dc_network(it="5: 4"), None)
    assert a["fingerprint"] != b["fingerprint"]


def test_a_topology_on_the_network_load_replaces_the_assumed_one(project):
    out = P.build(project, _dc_network(it_source="12-pulse"), None)
    ups = _emission(out, "ups_rectifiers")
    assert ups["harmonic_source"] == "12-pulse"
    assert ups["spectrum_source"] == "demo default (12-pulse)"
    assert "network Load it_load" in ups["source"]


@pytest.mark.parametrize(
    "bad", ["5 20", "1: 3", "5: -1", "5: 3, 5: 4", "5: nan", "5: inf", "5.5: 3"]
)
def test_a_malformed_network_spectrum_is_a_gap_never_the_demo_shape(project, bad):
    out = P.build(project, _dc_network(it=bad), None)
    ups = _emission(out, "ups_rectifiers")
    assert not ups["spectrum_source"].startswith("demo")
    gap = next(g for g in out["data_gaps"] if g["key"] == "pq:spectrum:ups_rectifiers")
    assert "it_load" in gap["why"] and "cannot be read" in gap["why"]
    assert out["verdict"] != "pass"


def test_an_unreadable_network_topology_is_a_gap(project):
    out = P.build(project, _dc_network(it_source="9-pulse"), None)
    gap = next(g for g in out["data_gaps"] if g["key"] == "pq:spectrum:ups_rectifiers")
    assert "cannot be read" in gap["why"] and out["verdict"] != "pass"


def test_blank_network_attributes_fall_back_to_the_template(project):
    base = P.build(project, _network(), None)
    blank = P.build(project, _dc_network(it="", cooling=float("nan")), None)
    assert blank["fingerprint"] == base["fingerprint"]
    assert blank["demo_units"] == 2


def test_no_network_keeps_the_template_set(project):
    out = P.build(project, None, None)
    assert out["demo_units"] == 2


def test_a_spectrum_gap_names_the_load_field_that_supplies_it(project):
    out = P.build(project, _dc_network(), None)
    gap = next(g for g in out["data_gaps"] if g["key"] == "pq:spectrum:cooling_drives")
    assert gap["fix"] == {
        "section": "loads",
        "panel": None,
        "component": "Load",
        "entity": "cooling",
        "field": "harmonic_spectrum",
    }
    bad = P.build(project, _dc_network(it="5 20"), None)
    assert (
        next(g for g in bad["data_gaps"] if g["key"] == "pq:spectrum:ups_rectifiers")[
            "fix"
        ]["entity"]
        == "it_load"
    )


def test_without_the_load_a_spectrum_gap_has_no_fix(project):
    out = P.build(project, _network(), None)
    gap = next(g for g in out["data_gaps"] if g["key"] == "pq:spectrum:cooling_drives")
    assert gap.get("fix") is None
    # the Loads there, a gap that is not a spectrum's never gets their field
    out = P.build(project, _dc_network(), None)
    assert all(
        g.get("fix") is None
        for g in out["data_gaps"]
        if not g["key"].startswith("pq:spectrum:")
    )


def test_the_source_names_what_the_load_states(project):
    spectrum = _emission(
        P.build(project, _dc_network(it="5: 3"), None), "ups_rectifiers"
    )
    assert spectrum["source"].startswith(
        "harmonic spectrum from network Load it_load · "
    )
    assert (
        spectrum["harmonic_source"] == "active-front-end"
    )  # the assumed topology stays
    topo = _emission(
        P.build(project, _dc_network(it_source="12-pulse"), None), "ups_rectifiers"
    )
    assert topo["source"].startswith(
        "harmonic source 12-pulse from network Load it_load · "
    )
    both = _emission(
        P.build(project, _dc_network(it="5: 3", it_source="12-pulse"), None),
        "ups_rectifiers",
    )
    assert both["source"].startswith(
        "harmonic source 12-pulse and harmonic spectrum from network Load it_load · "
    )


def test_an_unreadable_gap_is_flagged_in_fixed_words(project):
    out = P.build(project, _dc_network(it="5: -1"), None)
    gap = next(g for g in out["data_gaps"] if g["key"] == "pq:spectrum:ups_rectifiers")
    assert (
        gap["unreadable"] is True and "-1" not in gap["why"] and "; " not in gap["why"]
    )
    ok = next(g for g in out["data_gaps"] if g["key"] == "pq:spectrum:cooling_drives")
    assert "unreadable" not in ok


def test_loads_without_harmonic_columns_keep_the_template(project):
    n = _network()
    n.add("Load", ["it_load", "cooling"], bus="site")
    assert (
        P.build(project, n, None)["fingerprint"]
        == P.build(project, _network(), None)["fingerprint"]
    )


def test_a_spectrum_column_on_other_loads_only_keeps_the_template(project):
    n = _network()
    n.add("Load", "offices", bus="site")
    n.loads["harmonic_spectrum"] = ["5: 3"]
    out = P.build(project, n, None)
    assert out["demo_units"] == 2


def test_a_build_without_gridspine_is_a_named_refusal_never_a_500(monkeypatch):
    """A stated spectrum needs the harmonic screen; a build without gridspine
    refuses in words (packaging test: gridspine is optional at runtime)."""
    from services.study_chain import pq_check

    monkeypatch.setitem(__import__("sys").modules, "gridspine.static", None)
    emissions = [{"unit": "ups_rectifiers"}]
    with pytest.raises(pq_check.PqCheckError, match="grid study engine"):
        P.network_emissions(emissions, _dc_network(it="5: 3"))


@pytest.mark.parametrize(
    "marker, exc, words",
    [
        ({"site": {"loads": [{"component": "Load", "name": "plant", "kind": "process"}]}}, P.NotADataCentre, "This project has none."),
        ({"site": {"loads": [{"component": "Load", "name": "plant", "kind": "it"}]}}, P.DataCentreNotKnown, "its set-up is missing"),
        ({}, P.DataCentreNotKnown, "the app can't tell"),
        (None, P.DataCentreNotKnown, "the app can't tell"),
        ("not json", P.DataCentreNotKnown, "the app can't tell"),
    ],
)  # fmt: skip
def test_no_check_says_whether_there_is_a_data_centre_load(
    tmp_path, marker, exc, words
):
    import pypsa

    n = pypsa.Network()
    n.add("Bus", "b", v_nom=20.0)
    n.add("Load", "plant", bus="b", p_set=1.0)
    if marker is not None:
        text = marker if isinstance(marker, str) else json.dumps(marker)
        (tmp_path / "eh_template.json").write_text(text)
    with pytest.raises(exc, match=words):
        P.checked(tmp_path, n, None)


def test_a_neighbouring_read_that_holds_the_lock_is_waited_out(
    client, api_project, monkeypatch
):
    """The page sends ``GET .../dc-load`` with this one, and that read holds
    the mutation lock for a moment: it is no write, so the check waits it out."""
    url = _url(api_project)
    ctx = SimpleNamespace(
        network="net",
        write_epoch=SimpleNamespace(value=0),
        mutation_lock=threading.RLock(),
    )
    monkeypatch.setattr(study_chain, "_resident", lambda *a: ctx)
    monkeypatch.setattr(
        "services.profile_gen.apply.commercial_timezone", lambda ctx: "Europe/Berlin"
    )
    monkeypatch.setattr(P, "build", lambda *a: {"state": "read"})
    held = threading.Event()

    def neighbour():
        with ctx.mutation_lock:
            held.set()
            time.sleep(0.15)

    t = threading.Thread(target=neighbour)
    t.start()
    held.wait()
    r = client.get(url)
    t.join()
    assert r.status_code == 200, r.json()
    assert r.json() == {"state": "read"}
