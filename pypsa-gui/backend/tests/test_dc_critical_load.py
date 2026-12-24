"""E6-04: the critical bus carries the IT load with its losses, at any PUE.

Without a typed critical share the bus follows the IT load hour by hour and the
rest of the facility load is cooling; the total is the same as before. A typed
share holds, and is refused below the IT load. A project stored with the
template's former fixed 75 % keeps it, with a notice, until an edit rewrites its
load series.
"""

from __future__ import annotations

import json
import pathlib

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
    with pytest.raises(
        DcLoadError, match=r"takes 79\.2% .* at most 20\.8%, got 20\.8%"
    ):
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
    def make(tid=SINGLE, typed=False, share=0.75, curtailable=0.0, loss=0.03):
        """A project whose stored share is ``share``, the template's or typed."""
        name = _make(client, tmp_path, monkeypatch, tid, "dc_before")
        ctx = session_ctx(client)
        from services import project_registry

        path = project_registry.project_dir(project_row(name)) / "eh_template.json"
        meta = json.loads(path.read_text())
        meta["dc_load"]["spec"]["critical_share"] = share
        meta["dc_load"]["spec"]["curtailable_share"] = curtailable
        meta["dc_load"]["spec"]["ups_distribution_loss_share"] = loss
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
def test_a_spec_edit_that_leaves_the_load_as_it_is_leaves_the_share(
    client, project, typed
):
    name, ctx = project(typed=typed)
    before = _loads(ctx)
    r = _put(client, name, site_latitude=51.0)  # the same climate zone
    assert r.status_code == 200, r.text
    assert "critical_bus" not in r.json()
    assert _loads(ctx).equals(before)
    assert _marker(client, name)["spec"]["critical_share"] == 0.75


def test_no_room_beside_the_curtailable_share_keeps_the_share_and_says_so(
    client, project
):
    name, ctx = project(curtailable=0.25)
    row = _share_row(client, name)
    assert row["notice_fix"] is False
    assert "curtailable share of 25 % leaves at most 75 %" in row["notice"]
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
        json={
            "anchor": {"lat": lat, "lng": 8.5, "source": "manual", "confirmed": True},
            "expected_revision": 0,
        },
    )
    assert r.status_code == 200, r.text
    return r.json()["site_location"]


@pytest.mark.parametrize("typed", [False, True])
def test_confirming_the_site_names_the_bus_it_moved_or_why_it_could_not(
    client, project, typed
):
    name, _ctx = project(typed=typed)
    out = _confirm_site(client, name, 24.7)
    if typed:
        assert out["ambient"] == "skipped" and "critical_bus" not in out
        assert "the typed critical share is below the IT load" in out["ambient_reason"]
    else:
        assert out["ambient"] == "updated"
        assert set(out["critical_bus"]) == {"before_mw", "after_mw", "short_mw"}


def test_turning_the_plant_off_reports_no_move_when_the_bus_is_the_same(
    client, project
):
    name, _ctx = project()
    r = _put(client, name, cooling={"type": "dry"})
    assert r.status_code == 200, r.text
    r = _put(client, name, cooling=None)
    assert r.status_code == 200, r.text
    assert "critical_bus" not in r.json()
    assert _marker(client, name)["spec"]["critical_share"] is None


def test_turning_the_plant_off_with_a_smaller_it_load_reports_no_shortfall(
    client, project
):
    """Before it the bus carried what the plant left, so it was not short."""
    name, _ctx = project()
    assert _put(client, name, cooling={"type": "dry"}).status_code == 200
    r = _put(client, name, cooling=None, phases=_less_it(client, name))
    assert r.status_code == 200, r.text
    assert r.json()["critical_bus"]["short_mw"] == 0.0


def _less_it(client, name):
    phases = _marker(client, name)["spec"]["phases"]
    return [{"it_mw": p["it_mw"] * 0.9} for p in phases]


def test_a_bus_that_follows_the_it_load_already_reports_no_move(client, project):
    name, ctx = project(share=None)
    before = _loads(ctx)
    r = _put(client, name, phases=_less_it(client, name))
    assert r.status_code == 200, r.text
    assert not np.allclose(_loads(ctx)["it_load"], before["it_load"])
    assert "critical_bus" not in r.json()


_DRY = {"type": "dry"}


@pytest.mark.parametrize(
    "patches",
    [
        [{"cooling": _DRY}, {"pue_at_design": 1.35}, {"critical_share": None}],
        [{"cooling": _DRY, "critical_share": None}],
    ],
)
def test_a_cooling_plant_leaves_the_stored_share_and_reports_no_move(
    client, project, patches
):
    """With a plant the bus carries what the plant leaves, not a share."""
    name, _ctx = project()
    for patch in patches:
        r = _put(client, name, **patch)
        assert r.status_code == 200, r.text
        assert "critical_bus" not in r.json()
        kept = None if "critical_share" in patch else 0.75
        assert _marker(client, name)["spec"]["critical_share"] == kept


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


# ── no reliability pass on a critical load below the IT load ──────────────

_STORED = {
    "critical_share": 0.75,
    "curtailable_share": 0.25,
}  # at the preset PUE of 1.3


def _old_project(directory, **fields):
    """A data centre's marker made before E6-04, saved in ``directory``."""
    spec = {**T.dc_load_preset(SINGLE), **fields}
    (directory / "eh_template.json").write_text(
        json.dumps({"id": SINGLE, "dc_load": {"spec": spec}})
    )
    return directory


def test_the_note_is_there_only_while_the_bus_is_too_small(tmp_path):
    from services.adequacy.critical_load import short_note

    assert short_note(None) is None and short_note(tmp_path) is None
    assert "35.1 MW against 37.1 MW" in short_note(_old_project(tmp_path, **_STORED))
    plant = {**_STORED, "cooling": {"type": "dry"}}  # the plant carries its own bus
    for fits in (
        {},
        {"critical_share": 0.8},
        {**_STORED, "pue_at_design": 1.38},
        plant,
    ):
        assert short_note(_old_project(tmp_path, **fits)) is None
    (tmp_path / "eh_template.json").write_text("{")
    assert short_note(tmp_path) is None


def test_the_set_up_row_shows_the_share_that_holds():
    from services.dc_load_inputs import TEMPLATE, _critical

    def row(**fields):
        spec = DataCentreLoadSpec.model_validate({**T.dc_load_preset(SINGLE), **fields})
        return _critical(spec, "user", False)

    follows, typed = row(), row(critical_share=0.8)
    assert (follows["value"], follows["source"]) == (None, TEMPLATE)
    assert follows["display_value"] == pytest.approx(103 / 1.3, abs=1e-4)
    assert (typed["value"], typed["display_value"], typed["source"]) == (
        0.8,
        80.0,
        "user",
    )


def test_a_project_without_its_two_load_series_never_counts_as_unchanged():
    from services.dc_load_update import _series_stay

    assert _series_stay(None, T, SINGLE, None, None) is False
    spec = T.dc_load_create(SINGLE, {})[0]
    n = T.build_eh_datacenter(load_spec=spec)
    n.loads_t.p_set = n.loads_t.p_set[["it_load", "cooling"]]
    assert _series_stay(n, T, SINGLE, spec, None) is True
    n.loads_t.p_set = n.loads_t.p_set.iloc[:, :0]
    assert _series_stay(n, T, SINGLE, None, None) is False


def test_the_refusal_names_the_typed_share_in_percent():
    from services.dc_load_profile import check_critical_load

    spec = DataCentreLoadSpec.model_validate(
        {**T.dc_load_preset(SINGLE), "critical_share": 0.75}
    )
    with pytest.raises(
        DcLoadError, match=r"critical_share: 75 % of .* \(at least 79\.3 %\)"
    ):
        check_critical_load(spec)


@pytest.mark.parametrize(
    "verdict, note, want",
    [
        ("pass", "short", "inconclusive"),
        ("pass", None, "pass"),
        ("fail", "short", "fail"),
        ("inconclusive", "short", "inconclusive"),
    ],
)
def test_a_stored_pass_is_withheld_and_a_miss_stays(verdict, note, want):
    from services.adequacy.critical_load import withheld_report
    from services.adequacy.eh_review import review_report

    body = {
        "certified": verdict == "pass",
        "sections": {
            "certification": {
                "status": "ok",
                "note": None,
                "payload": {
                    "verdict": verdict,
                    "confident": verdict == "pass",
                    "mc_lole_h": 0.0,
                    "target_lole_h": 1.0,
                    "lole_ci": [0.0, 0.1],
                    "horizon_years": 1.0,
                },
            }
        },
    }
    kept = json.dumps(body)
    out = withheld_report(body, note)
    assert json.dumps(body) == kept
    cert = out["sections"]["certification"]["payload"]
    assert cert["verdict"] == want
    changed = verdict == "pass" and note is not None
    assert (out is body) is not changed
    assert ("critical_load_note" in cert) is changed
    assert out["certified"] is (want == "pass")
    review = review_report(out)
    assert review["summary"].get("critical_load_note") == (note if changed else None)
    if changed:
        assert cert["confident"] is False
        titles = [f["title"] for f in review["findings"]]
        assert "Certification not decided. short" in titles


def test_a_report_without_a_certification_is_left_alone():
    from services.adequacy.critical_load import withheld_report

    for body in (
        {},
        {"sections": {}},
        {"sections": {"certification": {"payload": None}}},
    ):
        assert withheld_report(body, "short") is body


def test_the_monte_carlo_goal_and_the_loops_read_not_confident():
    from services.adequacy.lole_verdict import lole_verdict, not_confident_copy

    met = lole_verdict(0.5, [0.2, 0.8], 1.0, 0.1, 500, 10000)
    held = lole_verdict(0.5, [0.2, 0.8], 1.0, 0.1, 500, 10000, withheld="Too small.")
    assert met["verdict"] == "pass" and "withheld" not in met
    assert (held["verdict"], held["confident"], held["withheld"]) == (
        "not_confident",
        False,
        "Too small.",
    )
    assert (
        lole_verdict(1.5, [1.2, 1.8], 1.0, 0.1, 500, 10000, withheld="Too small.")[
            "verdict"
        ]
        == "miss"
    )
    words = not_confident_copy(
        {"goal": held, "lole_hours": 0.5, "lole_ci": [0.2, 0.8]}, 1.0, "ε = 1"
    )
    assert "it is not a pass. Too small. The study ran on a copy" in words


def test_a_loop_on_a_withheld_project_never_reports_met():
    from tests.test_adequacy_coupling import Fake, _run

    script = [
        {
            "hash": h,
            "lole": 1.0,
            "cost_eur": c,
            "ens_mwh": 400.0,
            "cap_mwh": 1000.0,
            "binding": "voll",
        }
        for h, c in (("A", 1000.0), ("B", 1100.0), ("C", 1200.0))
    ]
    assert _run(Fake(script), target=3.0, max_solves=1)["status"] == "met"
    res = _run(Fake(script), target=3.0, max_solves=1, withheld="Too small.")
    assert res["status"] == "not_confident" and res["final"] is None
    assert res["nearest"]["mc"]["goal"]["withheld"] == "Too small."


@pytest.mark.parametrize("kind", ["coupling", "margin"])
def test_both_loop_runners_pass_the_note_of_the_project(kind):
    """Read from the source: a run of either loop takes minutes."""
    import importlib
    import inspect

    src = inspect.getsource(
        importlib.import_module(f"services.adequacy.{kind}_loop_runner")
    )
    assert "load_note[0] = private.critical_load_note" in src
    assert "withheld=load_note[0]" in src


def test_the_grid_checks_read_no_pass_from_a_withheld_study(tmp_path):
    from tests import test_grid_readiness as GR

    d, n = GR._project(tmp_path, SINGLE, dc_load={"critical_share": 0.8})
    study = GR._study(0.1, [0.0, 0.2])
    study["report"]["sections"]["certification"]["payload"]["verdict"] = "pass"

    def lole():
        card = GR.G.grid_readiness(d, n, GR.PROFILE, eh_study=study, study_edited=False)
        return GR._rows(card)["lole"]

    assert lole()["verdict"] == "pass"
    path = d / "eh_template.json"
    meta = json.loads(path.read_text())
    meta["dc_load"]["spec"]["critical_share"] = 0.75
    path.write_text(json.dumps(meta))
    assert lole()["verdict"] == "warn"
    assert "carries less than the IT load" in lole()["note"]


def test_the_study_withholds_the_pass_at_a_pue_of_1_3_with_75_and_25_percent(project):
    """The whole hub study on the project, with a goal it would meet."""
    import queue
    import threading

    from services.adequacy import eh_study
    from services.adequacy.eh_study_runner import _PACK_FACTORY, apply_pack_overrides
    from services.pypsa_service import PyPSAService
    from services.solver_service import SolverConfig

    _name, ctx = project(share=0.75, curtailable=0.25)

    def run(goal):
        meta = T.TEMPLATE_META[SINGLE]
        pack = apply_pack_overrides(
            _PACK_FACTORY[meta["recommended_archetype"]](),
            {**(meta.get("pack_overrides") or {}), "target_lole_h": goal},
        )
        report = eh_study.run_eh_study(
            ctx.network,
            pack,
            SolverConfig(voll=T.SOLVER_CONFIG["voll"]),
            lock=PyPSAService.get_lock(),
            stop_event=threading.Event(),
            log_queue=queue.SimpleQueue(),
            source_ctx=ctx,
            mc_seed=1,
            stages=("apply_pack", "ens_solve", "mc_certify", "assemble"),
        )
        return report, report.sections["certification"]

    report, cert = run(5000.0)
    assert cert.payload["verdict"] == "inconclusive" and report.certified is False
    assert "35.1 MW against 37.1 MW" in cert.payload["critical_load_note"]
    assert cert.note == cert.payload["critical_load_note"]
    report, cert = run(1.0)  # a miss stays a miss
    assert (
        cert.payload["verdict"] == "fail" and "critical_load_note" not in cert.payload
    )
    # and with a set-up whose bus carries the IT load, it passes
    path = pathlib.Path(ctx.storage_dir) / "eh_template.json"
    meta = json.loads(path.read_text())
    meta["dc_load"]["spec"].update(critical_share=None, curtailable_share=0.0)
    path.write_text(json.dumps(meta))
    T.apply_dc_profile_to_network(
        ctx.network, SINGLE, DataCentreLoadSpec.model_validate(meta["dc_load"]["spec"])
    )
    report, cert = run(5000.0)
    assert cert.payload["verdict"] == "pass" and report.certified is True
    # That stored pass is withheld when it is read on a set-up that falls short,
    # from the stored report and from the study record alike.
    from services.adequacy.eh_report import (
        eh_reference_design_http_payload,
        export_reference_design,
        store_eh_report,
    )
    from services.adequacy.eh_review import review_latest

    stored: dict = {}
    store_eh_report(stored, report)
    record = {"status": "done", "report": export_reference_design(report)}

    def reads():
        for store in (stored, {}):
            body, status = eh_reference_design_http_payload(store, record)
            assert status == 200
            yield body["certified"], review_latest(store, record)["summary"]

    token = PyPSAService.bind_request_context(ctx)
    try:
        for certified, summary in reads():
            assert certified is True and "critical_load_note" not in summary
        meta["dc_load"]["spec"].update(critical_share=0.75, curtailable_share=0.25)
        path.write_text(json.dumps(meta))
        for certified, summary in reads():
            assert certified is False
            assert "35.1 MW against 37.1 MW" in summary["critical_load_note"]
    finally:
        PyPSAService._request_ctx.reset(token)


def test_a_typed_share_and_the_curtailable_share_hold_the_load_once():
    from pydantic import ValidationError

    preset = {**T.dc_load_preset(SINGLE), "critical_share": 0.8}
    DataCentreLoadSpec.model_validate({**preset, "curtailable_share": 0.2})
    with pytest.raises(
        ValidationError, match=r"critical_share \+ curtailable_share must be"
    ):
        DataCentreLoadSpec.model_validate({**preset, "curtailable_share": 0.25})


def _open(client, name):
    """What the app sends when a project is opened."""
    r = _put(client, name, correct_on_opening=True)
    assert r.status_code == 200, r.text
    return r.json()


def test_opening_corrects_the_bus_once_and_an_undo_holds_for_everyone(
    client, project, session_ctx
):
    name, ctx = project()
    before, marker = _loads(ctx), _marker(client, name)
    moved = _open(client, name)["critical_bus"]
    after = _loads(session_ctx(client))
    assert moved["before_mw"] == pytest.approx(before["it_load"].max())
    assert moved["after_mw"] == pytest.approx(after["it_load"].max())
    assert moved["short_mw"] > 1.0
    row = _share_row(client, name)
    assert "notice" not in row and row["source"] == "template default"
    assert "critical_share" in _marker(client, name)["assumed"]
    assert "critical_bus" not in _open(
        client, name
    )  # the next person: nothing left to do
    assert client.post("/api/network/undo").status_code == 200
    assert np.allclose(_loads(session_ctx(client)), before, rtol=1e-12)
    kept = _marker(client, name)
    assert kept["spec"] == marker["spec"]
    assert "critical_share" not in kept["assumed"]  # reads as a person's from now on
    assert "critical_bus" not in _open(client, name)  # for everyone
    assert np.allclose(_loads(session_ctx(client)), before, rtol=1e-12)
    row = _share_row(client, name)
    assert "notice" in row and row["source"] == "user" and row["notice_fix"] is True
    assert client.get("/api/network/undo/info").json()["depth"] == 0


def test_after_the_undo_an_edit_goes_through_and_leaves_the_share(
    client, project, session_ctx
):
    name, _ctx = project()
    _open(client, name)
    assert client.post("/api/network/undo").status_code == 200
    r = _put(client, name, pue_at_design=1.2)
    assert r.status_code == 200, r.text
    assert "critical_bus" not in r.json() and r.json()["series_changed"]
    assert _marker(client, name)["spec"]["critical_share"] == 0.75
    it, rest = _loads(session_ctx(client)).to_numpy().T
    assert np.allclose(it, 3 * rest)  # 75 % of the new load
    assert "notice" in _share_row(client, name)
    assert _put(client, name, pue_at_design=1.02).status_code == 422
    # "Correct now" in the card
    assert (
        _put(client, name, critical_share=None).json()["critical_bus"]["short_mw"] > 1.0
    )
    assert "notice" not in _share_row(client, name)


def _saved_loads(directory):
    import pypsa

    p = pypsa.Network(str(directory / "network.nc")).loads_t.p_set
    return p[["it_load", "cooling"]]


def test_the_correction_is_saved_in_its_own_request(client, project, session_ctx):
    """A tab closed right after it leaves set-up and network saying the same."""
    name, ctx = project()
    directory = pathlib.Path(ctx.storage_dir)
    _open(client, name)
    assert _marker(client, name)["spec"]["critical_share"] is None
    now = _loads(session_ctx(client)).to_numpy()
    assert np.allclose(_saved_loads(directory).to_numpy(), now, rtol=1e-9)


@pytest.mark.parametrize("fails", ["save", "marker"])
def test_a_correction_that_cannot_be_written_leaves_the_project_as_it_was(
    client, project, session_ctx, monkeypatch, fails
):
    import services.adequacy.dc_backup as backup
    from routers import projects

    name, ctx = project()
    before, marker = _loads(ctx), _marker(client, name)
    raw = (pathlib.Path(ctx.storage_dir) / "eh_template.json").read_bytes()

    def broken(*_a, **_k):
        raise OSError("disk full")

    with monkeypatch.context() as m:
        m.setattr(
            *(
                (projects, "_save_context")
                if fails == "save"
                else (backup, "_write_meta")
            ),
            broken,
        )
        assert _put(client, name, correct_on_opening=True).status_code == 500
    now = session_ctx(client)
    assert np.allclose(_loads(now), before, rtol=1e-12)
    assert _marker(client, name) == marker
    assert (pathlib.Path(now.storage_dir) / "eh_template.json").read_bytes() == raw
    info = client.get("/api/network/undo/info").json()
    assert info["depth"] == 0 and info["unsaved"]  # the next save puts the file right
    assert "notice" in _share_row(client, name)


@pytest.mark.parametrize(
    "odd",
    [
        {"spec": []},
        {"spec": None},
        {"critical_share": "three quarters"},
        {"critical_share": 10**400},
        {"pue_at_design": 10**400},
        {"pue_at_design": float("nan")},
        {"curtailable_share": {}},
        {"phases": 3},
        {"assumed": {"critical_share": 1}, "critical_share": 0.7},
        {"mark": "yes"},
        {"mark": None},
        {"mark": 0},
        {"mark": True},
        "[1]",
        "{",
    ],
    ids=str,
)
def test_an_imported_set_up_that_cannot_be_read_is_never_corrected(tmp_path, odd):
    from services.dc_load_update import CORRECTED_KEY, due_on_opening

    path = tmp_path / "eh_template.json"
    spec = {**T.dc_load_preset(SINGLE), "critical_share": 0.75}
    meta = {"id": SINGLE, "dc_load": {"spec": spec, "assumed": list(FIELDS)}}
    path.write_text(json.dumps(meta))
    assert due_on_opening(tmp_path, T) is True
    if isinstance(odd, str):
        path.write_text(odd)
    else:
        for key, value in odd.items():
            if key == "mark":
                meta[CORRECTED_KEY] = value
            elif key in ("spec", "assumed"):
                meta["dc_load"][key] = value
            elif isinstance(meta["dc_load"]["spec"], dict):
                meta["dc_load"]["spec"][key] = value
        path.write_text(json.dumps(meta))
    assert due_on_opening(tmp_path, T) is False


@pytest.mark.parametrize("block", [{}, {"dc_load": None}, {"dc_load": {"spec": None}}])
def test_a_marker_without_a_set_up_holds_no_share_of_a_person(block):
    from services.dc_assumed import CORRECTED_KEY, share_kept_by_a_person

    assert share_kept_by_a_person({**block, CORRECTED_KEY: True}) is False


def test_no_assistant_tool_takes_the_correction_on_opening():
    from services import chat_tools

    src = pathlib.Path(chat_tools.__file__).parents[1]
    for folder in ("harness", "services"):
        for path in (src / folder).rglob("*.py"):
            assert "correct_on_opening" not in path.read_text(encoding="utf-8"), path


@pytest.mark.parametrize("unsaved", ["edit", "result"])
def test_opening_corrects_nothing_on_top_of_unsaved_changes(client, project, unsaved):
    """The app saves right after its correction, and would save them with it."""
    from services import dirty_state

    name, ctx = project()
    before, marker = _loads(ctx), _marker(client, name)
    if unsaved == "edit":
        bus = {"name": "added", "v_nom": 110.0}
        assert client.post("/api/network/buses", json=bus).status_code in (200, 201)
    else:
        dirty_state.mark_dirty(ctx)
    assert "critical_bus" not in _open(client, name)
    assert _loads(ctx).equals(before) and _marker(client, name) == marker


def test_two_people_opening_at_once_give_one_correction(client, project, session_ctx):
    from concurrent.futures import ThreadPoolExecutor

    name, _ctx = project()
    depth = client.get("/api/network/undo/info").json()["depth"]
    with ThreadPoolExecutor(4) as pool:
        answers = list(pool.map(lambda _i: _open(client, name), range(4)))
    assert sum("critical_bus" in a for a in answers) == 1
    assert client.get("/api/network/undo/info").json()["depth"] == depth + 1


@pytest.mark.parametrize(
    "made",
    [{"typed": True}, {"share": 0.8}, {"curtailable": 0.25}],
    ids=["typed", "fits", "no room"],
)
def test_opening_leaves_every_other_share_alone(client, project, made):
    name, ctx = project(**made)
    before, marker = _loads(ctx), _marker(client, name)
    assert "critical_bus" not in _open(client, name)
    assert _loads(ctx).equals(before) and _marker(client, name) == marker


def test_opening_never_replaces_an_edited_series_or_carries_an_edit(client, project):
    name, ctx = project()
    r = _put(client, name, correct_on_opening=True, pue_at_design=1.2)
    assert r.status_code == 422 and r.json()["detail"]["field"] == "correct_on_opening"
    ctx.network.loads_t.p_set["it_load"] *= 1.1
    before, marker = _loads(ctx), _marker(client, name)
    r = _put(client, name, correct_on_opening=True)
    assert (
        r.status_code == 409 and r.json()["detail"]["error_kind"] == "dc_series_edited"
    )
    assert _loads(ctx).equals(before) and _marker(client, name) == marker


def test_opening_corrects_nothing_while_the_time_steps_leave_out_stored_load(
    client, project
):
    """The card's notice stays, as after any refusal."""
    name, ctx = project()
    for load in ("it_load", "cooling"):  # as a save stores them
        ctx.user_ts[("loads", "p_set", load)] = ctx.network.loads_t.p_set[load].copy()
    ctx.network.set_snapshots(ctx.network.snapshots[:48])
    before, marker = _loads(ctx), _marker(client, name)
    r = _put(client, name, correct_on_opening=True)
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["error_kind"] == "dc_range_shortened"
    assert _loads(ctx).equals(before) and _marker(client, name) == marker


def test_opening_a_project_without_a_data_centre_changes_nothing(tmp_path):
    from services.dc_load_update import due_on_opening

    assert due_on_opening(tmp_path, T) is False


def test_clearing_a_share_that_moves_no_load_reports_no_move(
    client, project, monkeypatch
):
    name, _ctx = project(typed=True)
    # The route loads its own copy of the templates.
    monkeypatch.setattr("routers.campus_electrical._eh_templates", lambda: T)
    monkeypatch.setattr(T, "apply_dc_profile_to_network", lambda *_a, **_k: None)
    r = _put(client, name, critical_share=None)
    assert r.status_code == 200, r.text
    assert "critical_bus" not in r.json()


def test_after_the_undo_a_typed_share_is_checked_as_any_other(client, project):
    name, _ctx = project()
    _open(client, name)
    assert client.post("/api/network/undo").status_code == 200
    marker = _marker(client, name)
    r = _put(client, name, critical_share=0.5)
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["field"] == "dc_load.critical_share"
    assert _marker(client, name) == marker


@pytest.mark.parametrize("undone", [True, False])
def test_a_kept_share_accepts_the_lowest_pue_that_holds_the_losses(
    client, project, undone
):
    """A PUE of exactly 1 + the losses, which a new set-up accepts too."""
    name, _ctx = project(curtailable=0.0 if undone else 0.25, loss=0.1)
    if undone:
        _open(client, name)
        assert client.post("/api/network/undo").status_code == 200
    r = _put(client, name, pue_at_design=1.09)
    assert r.status_code == 422, r.text
    assert "UPS and distribution losses need" in r.json()["detail"]["message"]
    r = _put(client, name, pue_at_design=1.1)
    assert r.status_code == 200, r.text
    assert _marker(client, name)["spec"]["critical_share"] == 0.75


def test_clearing_the_share_in_the_card_says_by_how_much_the_bus_moved(client, project):
    name, _ctx = project(typed=True)
    r = _put(client, name, critical_share=None)
    assert r.status_code == 200, r.text
    assert r.json()["critical_bus"]["short_mw"] > 1.0
