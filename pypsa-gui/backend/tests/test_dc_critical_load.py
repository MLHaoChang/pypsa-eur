"""E6-04: the critical bus carries the IT load with its losses, at any PUE.

Without a typed critical share the bus follows the IT load hour by hour and the
rest of the facility load is cooling; the total is the same as before. A typed
share holds, and is refused below the IT load. A project stored with the
template's former fixed 75 % keeps it, with a notice, until an edit rewrites its
load series.
"""

from __future__ import annotations

import json

import numpy as np
import pytest

from models.flex_archetypes import DataCentreLoadSpec
from project_templates import eh_templates as T
from services import dc_load_profile as P
from services.dc_assumed import FIELDS, LEGACY_CRITICAL_SHARE, read_assumed
from services.dc_load_profile import DcLoadError
from services.results.lcoe_caveat import critical_share
from tests.test_dc_load_update import _loads, _make, _marker

SINGLE, STAGED = "eh_datacenter", "eh_datacenter_staged"
DC = [SINGLE, STAGED]


def _p(tid, **body):
    return T.BUILDERS[tid](load_spec=T.dc_load_spec(tid, body)).loads_t.p_set


def _it(tid, spec):
    """IT MW per hour, from the utilisation shape and the phase in service."""
    if tid == SINGLE:
        n = T.BUILDERS[tid]()
        return spec.phases[0].it_mw * P.utilisation(spec, n.snapshots, "UTC")
    u = P.utilisation(spec, T.SNAPSHOTS, "UTC")
    return np.concatenate([p.it_mw * u for p in spec.phases])


# ── the load in every hour ────────────────────────────────────────────────


@pytest.mark.parametrize("tid", DC)
@pytest.mark.parametrize("pue", [1.03, 1.1, 1.3, 1.37])
@pytest.mark.parametrize("slope", [0.0, 0.02])
def test_the_bus_carries_the_it_load_with_its_losses_and_the_total_stays(
    tid, pue, slope
):
    body = {"pue_at_design": pue, "pue_temperature_slope_per_k": slope}
    p = _p(tid, **body)
    spec = T.dc_load_spec(tid, body)
    assert p["it_load"].to_numpy() == pytest.approx(1.03 * _it(tid, spec), rel=1e-12)
    assert (p["cooling"] >= -1e-12).all()
    # the facility load is the one a fixed 75 % split, in each hour and in all
    fixed = _p(tid, **body, critical_share=0.75)
    total, before = p["it_load"] + p["cooling"], fixed["it_load"] + fixed["cooling"]
    assert total.to_numpy() == pytest.approx(before.to_numpy(), rel=4e-16, abs=0)
    assert total.sum() == pytest.approx(before.sum(), rel=1e-15)


def test_the_finding_at_a_pue_of_1_1():
    """75 % of the facility load left up to 17.5 % of the IT load without backup."""
    body = {"pue_at_design": 1.1}
    need = 1.03 * _it(SINGLE, T.dc_load_spec(SINGLE, body))
    fixed = _p(SINGLE, **body, critical_share=0.75)["it_load"].to_numpy()
    assert (fixed / need).min() == pytest.approx(0.75 * 1.1 / 1.03)  # 0.80
    assert (_p(SINGLE, **body)["it_load"].to_numpy() >= need * (1 - 1e-12)).all()


@pytest.mark.parametrize("tid", DC)
def test_a_typed_share_is_applied_as_before(tid):
    spec = T.dc_load_spec(tid, {"critical_share": 0.85})
    p = _p(tid, critical_share=0.85)
    snaps = p.loc[2030].index if tid == STAGED else p.index
    it = [x.it_mw for x in spec.phases]
    want = np.concatenate([P.hourly_profile(spec, snaps, x, "UTC") for x in it])
    assert np.array_equal(p["it_load"].to_numpy(), 0.85 * want)
    assert np.array_equal(p["cooling"].to_numpy(), (1.0 - 0.85) * want)


def test_no_hour_has_a_pue_below_the_design_one():
    """The refusals read the design PUE alone: it is the lowest."""
    spec = T.dc_load_spec(SINGLE, {"pue_temperature_slope_per_k": 0.05})
    temps = np.array([-40.0, 0.0, spec.pue_design_temp_c, 45.0])
    got = P.pue(spec, temps)
    assert got.min() == got[0] == spec.pue_at_design and got[-1] > got[0]


# ── what is refused ───────────────────────────────────────────────────────


def _create(**body):
    return T.dc_load_create(SINGLE, body)[0]


@pytest.mark.parametrize(
    ("body", "field", "words"),
    [
        ({"pue_at_design": 1.02}, "pue_at_design", "at least 1.03"),
        ({"pue_at_design": 1.02, "critical_share": 1.0}, "pue_at_design", "1.03"),
        ({"critical_share": 0.792}, "critical_share", "at least 79.3 %"),
        ({"critical_share": 0.75}, "critical_share", "75 % of the facility load"),
        (
            {"ups_distribution_loss_share": 0.1, "critical_share": 0.8},
            "critical_share",
            "at least 84.7 %",
        ),
    ],
)
def test_a_set_up_that_leaves_it_load_off_the_bus_is_refused(body, field, words):
    with pytest.raises(DcLoadError, match=words) as e:
        P.check_critical_load(T.dc_load_spec(SINGLE, body))
    assert e.value.field == f"dc_load.{field}"


def test_the_stated_minimum_is_accepted_and_create_checks():
    P.check_critical_load(T.dc_load_spec(SINGLE, {"critical_share": 0.793}))
    P.check_critical_load(T.dc_load_spec(SINGLE, {"pue_at_design": 1.03}))
    assert _create(critical_share=0.793).critical_share == 0.793
    with pytest.raises(DcLoadError, match="79.3 %"):
        _create(critical_share=0.75)


def test_the_cooling_plant_reads_neither():
    plant = {"cooling": {"type": "dry"}}
    P.check_critical_load(
        T.dc_load_spec(SINGLE, {**plant, "critical_share": 0.1, "pue_at_design": 1.0})
    )
    assert _p(SINGLE, **plant).equals(_p(SINGLE, **plant, critical_share=0.75))


def test_the_curtailable_share_is_checked_against_the_it_loads_share():
    top = 1 - 1.03 / 1.3
    assert _create(curtailable_share=round(top, 4) - 1e-4)
    with pytest.raises(DcLoadError, match=r"takes 79\.2% .* at most 20\.8%, got 20\.8%"):
        _create(curtailable_share=round(top, 4) + 1e-4)


# ── stored set-ups and the readers of the share ───────────────────────────


def test_a_stored_share_dumps_as_it_was():
    raw = T.dc_load_spec(SINGLE, {"critical_share": 0.75}).model_dump(mode="json")
    assert raw["critical_share"] == 0.75
    again = DataCentreLoadSpec.model_validate(raw)
    assert json.dumps(again.model_dump(mode="json")) == json.dumps(raw)


@pytest.mark.parametrize("share", [None, LEGACY_CRITICAL_SHARE])
def test_a_marker_without_a_list_reads_the_former_share_as_the_templates(share):
    spec = T.dc_load_spec(SINGLE, {"critical_share": share}).model_dump(mode="json")
    preset = T.dc_load_preset(SINGLE)
    assert "critical_share" in read_assumed({"spec": spec}, preset)[0]
    typed = {**spec, "critical_share": 0.85}
    assert "critical_share" not in read_assumed({"spec": typed}, preset)[0]


def test_the_ledger_says_what_the_bus_carries():
    def split(**body):
        rows = T.dc_load_meta(SINGLE, T.dc_load_spec(SINGLE, body))["ledger"]
        return next(json.dumps(r) for r in rows if r["item"] == "load split")

    assert "IT load \\u00d7 1.03" in split() and "75 %" not in split()
    assert "critical share 0.85 of the facility load" in split(critical_share=0.85)
    plant = split(cooling={"type": "dry"})
    assert "no critical share is read" in plant and "None" not in plant


def test_the_cost_caveat_reads_no_data_centre_share():
    """It is the generic site's share; the data centre's never reaches it."""
    assert critical_share({"id": SINGLE, "params": {"critical_share": None}}) is None
    site = {"site_type": "industrial", "params": {"critical_share": 0.4}}
    assert critical_share(site) == 0.4


# ── a project made before ─────────────────────────────────────────────────


@pytest.fixture
def project(client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx):
    def make(tid=SINGLE, typed=False, share=0.75, curtailable=0.0):
        """A project whose stored share is ``share``, the template's or typed."""
        name = _make(client, tmp_path, monkeypatch, tid, "dc_before")
        ctx = session_ctx(client)
        from services import project_registry

        path = project_registry.project_dir(project_row(name)) / "eh_template.json"
        meta = json.loads(path.read_text())
        meta["dc_load"]["spec"]["critical_share"] = share
        meta["dc_load"]["spec"]["curtailable_share"] = curtailable
        assumed = [f for f in FIELDS if not (typed and f == "critical_share")]
        meta["dc_load"]["assumed"] = assumed
        path.write_text(json.dumps(meta))
        spec = DataCentreLoadSpec.model_validate(meta["dc_load"]["spec"])
        T.apply_dc_profile_to_network(ctx.network, tid, spec)
        return name, ctx

    return make


def _put(client, name, **patch):
    return client.put(f"/api/campus-electrical/{name}/dc-load", json=patch)


def _share_row(client, name):
    r = client.get(f"/api/campus-electrical/{name}/dc-load")
    assert r.status_code == 200, r.text
    return next(x for x in r.json()["inputs"] if x["key"] == "critical_share")


def test_opening_and_reading_change_nothing_and_show_the_notice(client, project):
    name, ctx = project()
    before, marker = _loads(ctx), _marker(client, name)
    row = _share_row(client, name)
    # 36 MW of IT: 0.75 × 1.3 × 36 = 35.1 against 1.03 × 36 = 37.1
    assert "35.1 MW against 37.1 MW" in row["notice"]
    assert "Energy Hub study" not in row["notice"]
    ctx.solver_state["eh_reference_design_report"] = {"x": 1}
    try:
        assert "worked out with this shortfall" in _share_row(client, name)["notice"]
    finally:
        ctx.solver_state.pop("eh_reference_design_report")
    assert _loads(ctx).equals(before) and _marker(client, name) == marker


def test_no_notice_where_the_bus_holds_the_it_load(client, project):
    name, _ctx = project(share=0.85, typed=True)
    assert "notice" not in _share_row(client, name)


@pytest.mark.parametrize("tid", DC)
def test_an_edit_of_the_load_moves_the_templates_share_and_says_so(
    client, project, session_ctx, tid
):
    name, ctx = project(tid)
    before, marker = _loads(ctx), _marker(client, name)
    r = _put(client, name, pue_at_design=1.2)
    assert r.status_code == 200, r.text
    after = _loads(ctx)
    needed = _p(tid, architecture="ac")["it_load"]
    short = float((needed.to_numpy() - before["it_load"].to_numpy()).max())
    assert short > 0.1
    assert r.json()["critical_bus"] == {
        "before_mw": pytest.approx(before["it_load"].max()),
        "after_mw": pytest.approx(after["it_load"].max()),
        "short_mw": pytest.approx(short),
    }
    block = _marker(client, name)
    assert block["spec"]["critical_share"] is None
    assert "critical_share" in block["assumed"]
    want = _p(tid, pue_at_design=1.2, architecture="ac")
    assert np.allclose(after["it_load"], want["it_load"], rtol=1e-12)
    assert "critical_bus" not in _put(client, name, pue_at_design=1.25).json()
    # one undo per edit puts the load back
    for _ in range(2):
        assert client.post("/api/network/undo").status_code == 200
    assert np.allclose(_loads(session_ctx(client)), before, rtol=1e-12)
    assert _marker(client, name) == marker


def test_an_edit_that_changes_no_load_leaves_the_share(client, project):
    name, ctx = project()
    before = _loads(ctx)
    for patch in ({"backup": {"mode": "genset"}}, {"pue_at_design": 1.3}):
        r = _put(client, name, **patch)
        assert r.status_code == 200, r.text
        assert "critical_bus" not in r.json()
    assert _loads(ctx).equals(before)
    assert _marker(client, name)["spec"]["critical_share"] == 0.75


def test_a_typed_share_below_the_it_load_refuses_the_edit(client, project):
    name, ctx = project(typed=True)
    before, marker = _loads(ctx), _marker(client, name)
    r = _put(client, name, pue_at_design=1.25)
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["field"] == "dc_load.critical_share"
    assert "at least 82.4 %" in r.json()["detail"]["message"]
    assert _loads(ctx).equals(before) and _marker(client, name) == marker
    # its way out: the share with the edit, or no share
    r = _put(client, name, pue_at_design=1.25, critical_share=None)
    assert r.status_code == 200, r.text
    assert _marker(client, name)["spec"]["critical_share"] is None


def test_a_typed_share_too_low_is_refused_at_the_stored_value_too(client, project):
    name, _ctx = project()
    marker = _marker(client, name)
    r = _put(client, name, critical_share=0.75)
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["field"] == "dc_load.critical_share"
    assert _marker(client, name) == marker


@pytest.mark.parametrize("typed", [False, True])
def test_a_spec_edit_that_leaves_the_load_as_it_is_leaves_the_share(client, project, typed):
    name, ctx = project(typed=typed)
    before = _loads(ctx)
    r = _put(client, name, site_latitude=51.0)  # the same climate zone
    assert r.status_code == 200, r.text
    assert "critical_bus" not in r.json()
    assert _loads(ctx).equals(before)
    assert _marker(client, name)["spec"]["critical_share"] == 0.75


def test_no_room_beside_the_curtailable_share_keeps_the_share_and_says_so(client, project):
    name, ctx = project(curtailable=0.25)
    row = _share_row(client, name)
    assert row["notice_fix"] is False
    assert "25 % leaves at most 75 %" in row["notice"]
    assert "a PUE at design of 1.38 or more" in row["notice"]
    r = _put(client, name, pue_at_design=1.35)
    assert r.status_code == 200, r.text
    assert "critical_bus" not in r.json()
    assert _marker(client, name)["spec"]["critical_share"] == 0.75
    # a PUE that cannot hold the losses is still refused, and one with room corrects it
    assert _put(client, name, pue_at_design=1.02).status_code == 422
    r = _put(client, name, pue_at_design=1.38)
    assert r.status_code == 200, r.text
    assert "critical_bus" in r.json()
    assert _marker(client, name)["spec"]["critical_share"] is None


def _confirm_site(client, name, lat):
    r = client.put(
        f"/api/projects/{name}/site-anchor",
        json={"anchor": {"lat": lat, "lng": 8.5, "source": "manual", "confirmed": True}, "expected_revision": 0},
    )
    assert r.status_code == 200, r.text
    return r.json()["site_location"]


@pytest.mark.parametrize("typed", [False, True])
def test_confirming_the_site_names_the_bus_it_moved_or_why_it_could_not(client, project, typed):
    name, _ctx = project(typed=typed)
    out = _confirm_site(client, name, 24.7)
    if typed:
        assert out["ambient"] == "skipped" and "critical_bus" not in out
        assert "the typed critical share is below the IT load" in out["ambient_reason"]
    else:
        assert out["ambient"] == "updated"
        assert set(out["critical_bus"]) == {"before_mw", "after_mw", "short_mw"}


def test_turning_the_plant_off_reports_no_move_when_the_bus_is_the_same(client, project):
    name, _ctx = project()
    r = _put(client, name, cooling={"type": "dry"})
    assert r.status_code == 200, r.text
    r = _put(client, name, cooling=None)
    assert r.status_code == 200, r.text
    assert "critical_bus" not in r.json()
    assert _marker(client, name)["spec"]["critical_share"] is None


# ── the architecture screen ───────────────────────────────────────────────


@pytest.mark.parametrize("body", [{}, {"critical_share": 0.85}])
def test_the_architecture_screen_splits_the_load_as_the_network_does(monkeypatch, body):
    from services import dc_architecture as A
    from services.adequacy import site_peak

    spec = T.dc_load_create(SINGLE, body)[0]
    n = T.BUILDERS[SINGLE](load_spec=spec)
    seen = []

    def peak_check(m, _island, unset=None):
        seen.append(m.loads_t.p_set[["it_load", "cooling"]].copy())
        return []

    monkeypatch.setattr(site_peak, "peak_check", peak_check)
    out = A.compare(
        n,
        spec,
        own_set=True,
        timezone="UTC",
        years=10,
        it_mw=36.0,
        island=None,
        energy_price_per_mwh=80.0,
    )
    own = n.loads_t.p_set[["it_load", "cooling"]]
    assert out["variants"][0]["own"]
    assert np.allclose(seen[0], own, rtol=1e-12)
    # every variant keeps the own load's share on the critical bus, hour by hour
    share = own["it_load"] / own.sum(axis=1)
    assert len(seen) == len(out["variants"]) > 1
    for p in seen[1:]:
        assert np.allclose(p["it_load"] / p.sum(axis=1), share, rtol=1e-12)
