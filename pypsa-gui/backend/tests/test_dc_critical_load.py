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
import time
from types import SimpleNamespace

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


@pytest.fixture
def decided_by_the_draws(monkeypatch):
    """Supply without failure data holds a pass back by itself; not here."""
    from services.adequacy import range_text

    monkeypatch.setattr(range_text, "without_data", lambda *_a, **_k: None)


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
    assert "the IT load needs 79.3 %" in row["notice"]
    assert "Only if the real PUE at design is 1.38 or more, enter it" in row["notice"]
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
    from services.adequacy.critical_load_gate import short_note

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
    from services.adequacy.critical_load_gate import withheld_report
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
    from services.adequacy.critical_load_gate import withheld_report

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
    assert "withheld=critical_load_gate.with_next(load_note[0])" in src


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
    assert "Data centre card, then run the Energy Hub study again." in lole()["note"]


def test_the_monte_carlo_goal_names_the_next_step(tmp_path):
    from services.adequacy import critical_load_gate, mc_loop_runner

    note = critical_load_gate.short_note(_old_project(tmp_path, **_STORED))
    assert critical_load_gate.with_next(None) is None
    assert critical_load_gate.with_next(note) == f"{note} {critical_load_gate.NEXT}"
    src = pathlib.Path(mc_loop_runner.__file__).read_text(encoding="utf-8")
    assert "withheld_goal(goal, assumed, load_note)" in src


def test_the_study_withholds_the_pass_at_a_pue_of_1_3_with_75_and_25_percent(
    project, decided_by_the_draws
):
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


def test_every_reader_of_a_stored_study_withholds_its_pass(client, project):
    """One stored study, read on all five ways, on a share that falls short and
    on one that carries the IT load."""
    name, ctx = project(share=0.75, curtailable=0.25)
    cert = {
        "verdict": "pass",
        "confident": True,
        "mc_lole_h": 0.5,
        "target_lole_h": 3.0,
        "lole_h_per_year": 0.5,
        "lole_ci": [0.2, 0.8],
        "horizon_years": 1.0,
        "draws": 500,
    }
    ctx.solver_state["eh_study"] = {
        "status": "done",
        "network_revision": int(ctx.network_revision or 0),
        "report": {
            "archetype": "strong_grid",
            "pack_hash": "p",
            "assumptions_hash": "a",
            "completeness": {"certification": "ok"},
            "certified": True,
            "mc_lole_h": 0.5,
            "sections": {
                "certification": {"status": "ok", "note": None, "payload": cert}
            },
        },
    }
    assert client.post(f"/api/projects/{name}").status_code == 200

    def reads():
        def get(path):
            r = client.get(path)
            assert r.status_code == 200, (path, r.text)
            return r.json()

        study = get("/api/results/eh_study")["report"]
        design = get("/api/results/eh_reference_design")
        review = get("/api/results/eh_review")["summary"]
        why = get("/api/results/eh_study/why/verdict")
        compared = get(f"/api/projects/{name}/compare-state")["eh_study"]
        return study, design, review, why, compared

    study, design, review, why, compared = reads()
    for body in (study, design):
        held = body["sections"]["certification"]["payload"]
        assert body["certified"] is False and held["verdict"] == "inconclusive"
        assert "35.1 MW against 37.1 MW" in held["critical_load_note"]
    assert review["verdict"] == "inconclusive" and review["critical_load_note"]
    assert "pass" not in json.dumps(why) and "inconclusive" in json.dumps(why)
    assert compared["certified"] is False
    assert "35.1 MW against 37.1 MW" in compared["critical_load_note"]

    path = pathlib.Path(ctx.storage_dir) / "eh_template.json"
    meta = json.loads(path.read_text())
    meta["dc_load"]["spec"]["critical_share"] = 0.8
    meta["dc_load"]["spec"]["curtailable_share"] = 0.0
    path.write_text(json.dumps(meta))
    study, design, review, why, compared = reads()
    assert study["certified"] is design["certified"] is compared["certified"] is True
    assert review["verdict"] == "pass" and compared["critical_load_note"] is None
    assert "inconclusive" not in json.dumps(why)


def test_a_monte_carlo_run_of_the_project_withholds_its_pass(
    client, project, decided_by_the_draws
):
    """The run itself: a goal it meets by far, on a share that falls short and on
    one that carries the IT load."""
    from tests.test_reliability_goal import _put as put_config

    _name, ctx = project(share=0.75, curtailable=0.25)
    put_config(client, target_lole_h=8760.0)

    def goal():
        r = client.post("/api/results/mc", json={"draws": 32, "seed": 7})
        assert r.status_code == 200, r.text
        end = time.time() + 120
        while (got := client.get("/api/results/mc").json())["status"] == "running":
            assert time.time() < end, "the run did not finish"
            time.sleep(0.05)
        assert got["status"] == "done", got["error"]
        return got["result"]["goal"]

    held = goal()
    assert held["verdict"] == "not_confident"
    assert "35.1 MW against 37.1 MW" in held["withheld"]
    path = pathlib.Path(ctx.storage_dir) / "eh_template.json"
    meta = json.loads(path.read_text())
    meta["dc_load"]["spec"].update(critical_share=0.8, curtailable_share=0.0)
    path.write_text(json.dumps(meta))
    met = goal()
    assert met["verdict"] == "pass" and "withheld" not in met


def test_an_estimate_with_its_range_above_the_goal_is_withheld_too():
    """The other arm of a pass: the estimate and one more bad draw stay below."""
    from services.adequacy.lole_verdict import lole_verdict

    args = (0.5, [0.2, 1.3], 1.0, 0.1, 500, 10000)
    assert lole_verdict(*args)["verdict"] == "pass"
    held = lole_verdict(*args, withheld="Too small.")
    assert (held["verdict"], held["withheld"]) == ("not_confident", "Too small.")


def test_the_note_counts_the_largest_phase():
    from services.dc_load_inputs import critical_shortfall

    raw = {**T.dc_load_preset(STAGED), "critical_share": 0.75}
    note = critical_shortfall(DataCentreLoadSpec.model_validate(raw))
    assert "35.1 MW against 37.1 MW" in note and "36 MW of IT" in note


def test_a_layout_is_counted_again_on_the_moved_share(client, project):
    name, _ctx = project()
    assert _put(client, name, layout={}).status_code == 200
    before = _marker(client, name)["layout"]
    r = _put(client, name, pue_at_design=1.2)
    assert r.status_code == 200, r.text
    block = _marker(client, name)
    assert block["spec"]["critical_share"] is None

    def counted(share):
        raw = {k: v for k, v in block["spec"].items() if v is not None}
        spec = T.dc_load_spec(SINGLE, {**raw, "critical_share": share})
        return spec._layout_resolved.block()

    assert block["layout"] == counted(None) != counted(0.75)
    assert block["layout"] != before


def test_a_larger_it_load_does_not_say_the_old_bus_was_too_small(client, project):
    """0.8 carries the 36 MW it was entered for; 40 MW is the edit's own."""
    name, _ctx = project(share=0.8)
    phases = [{**p, "it_mw": 40.0} for p in _marker(client, name)["spec"]["phases"]]
    phases = [{"it_mw": p["it_mw"]} for p in phases]
    r = _put(client, name, phases=phases)
    assert r.status_code == 200, r.text
    assert r.json()["critical_bus"]["short_mw"] == 0.0


def _stage(period, verdict, hours):
    return {
        "period": period,
        "years": 1.0,
        "lole_h_per_year": hours,
        "lole_ci_h_per_year": [hours / 2, hours * 2],
        "verdict": verdict,
    }


def test_no_period_of_a_staged_plan_shows_a_pass():
    """E4-11 judges the goal in every period, and each says its own word."""
    from services.adequacy.critical_load_gate import FIELD, withheld
    from services.adequacy.lole_verdict import read_stages

    first, last = _stage("2030", "pass", 0.2), _stage("2040", "pass", 0.6)
    cert = {"verdict": "pass", "stages": [first, last], "worst_stage": last}
    held = withheld(cert, "short")
    stages, worst = read_stages(held)
    assert [s["verdict"] for s in stages] == ["inconclusive", "inconclusive"]
    assert worst["period"] == "2040" and worst["verdict"] == "inconclusive"
    assert held["worst_stage"]["verdict"] == held["verdict"] == "inconclusive"
    assert held[FIELD] == "short"
    assert first["verdict"] == cert["verdict"] == "pass"  # the stored one is left

    missed = _stage("2040", "fail", 9.0)
    held = withheld(
        {"verdict": "fail", "stages": [first, missed], "worst_stage": missed}, "short"
    )
    assert [s["verdict"] for s in held["stages"]] == ["inconclusive", "fail"]
    assert held["verdict"] == held["worst_stage"]["verdict"] == "fail"
    assert FIELD not in held  # a miss stays a miss, for its own reason


@pytest.mark.parametrize("odd", [3, "x", [1], [None], {"a": 1}])
def test_a_damaged_period_or_range_never_raises(odd):
    from services.adequacy.critical_load_gate import withheld

    cert = {"verdict": "pass", "stages": odd, "worst_stage": odd, "assumed_ranges": odd}
    held = withheld(cert, "short")
    assert held["verdict"] == "inconclusive"
    assert held["stages"] == odd and held["assumed_ranges"] is None


def _said(verdict):
    """Both cases of one unit on assumed failure data reach the goal."""
    from services.adequacy import range_certificate as RC

    good, bad = (
        {"lole_h_per_year": h, "lole_ci_h_per_year": [h / 2, 2 * h]} for h in (0.1, 0.6)
    )
    found = SimpleNamespace(cause=None, deciding=[], proven=True)
    return RC._said(found, {}, good, bad, verdict=verdict, shared=False)


def test_assumed_failure_data_does_not_call_a_withheld_goal_reached():
    from services.adequacy.critical_load_gate import NEXT, withheld, withheld_goal

    said = _said("pass")
    assert said["text"].startswith("Reached")
    held = withheld({"verdict": "pass", "assumed_ranges": said}, "short")
    assert "Reached" not in json.dumps(held)
    assert held["assumed_ranges"]["bad_case"] == said["bad_case"]
    goal = {"verdict": "pass", "confident": True, "settle_draws": None}
    goal, said = withheld_goal(goal, said, "short")
    assert goal["verdict"] == "not_confident" and goal["confident"] is False
    assert goal["settle_reason"] == goal["withheld"] == f"short {NEXT}"
    assert "Reached" not in json.dumps(said)


def test_the_check_keeps_a_miss_and_any_other_reason():
    from services.adequacy.critical_load_gate import withheld_goal

    miss = {"verdict": "miss", "settle_draws": None}
    battery = {
        "verdict": "not_confident",
        "settle_draws": None,
        "undecided_by_battery": True,
        "settle_reason": "the goal is met by only one of the two results",
    }
    for goal in (miss, battery, None):
        assert withheld_goal(goal, None, "short") == (goal, None)
    draws = {"verdict": "not_confident", "settle_draws": 900, "settle_reason": None}
    assert withheld_goal(draws, None, None) == (draws, None)
    held = withheld_goal(draws, None, "short")[0]  # no draw count settles it
    assert held["settle_draws"] is None and held["settle_reason"].startswith("short")


@pytest.mark.parametrize("sections", [None, [], {"certification": "x"}])
def test_a_damaged_certification_beside_a_pass_shows_none(sections):
    from services.adequacy.critical_load_gate import withheld_report

    body = {"certified": True, "sections": sections}
    assert withheld_report(body, "short") == {**body, "certified": False}
    assert withheld_report(body, None) is body


@pytest.mark.parametrize(
    "marker", ["[1]", "3", '{"id": []}', '{"id": "eh_datacenter", "dc_load": 4}']
)
def test_an_odd_set_up_withholds_nothing_and_never_raises(tmp_path, marker):
    from services.adequacy.critical_load_gate import short_note

    (tmp_path / "eh_template.json").write_text(marker)
    assert short_note(tmp_path) is None


def test_the_island_checks_show_no_pass_on_a_load_that_is_too_small(tmp_path):
    from tests import test_grid_readiness as GR

    d, n = GR._project(tmp_path, SINGLE, dc_load={"critical_share": 0.8})
    (d / "campus_electrical").mkdir()

    def rows(share, status):
        path = d / "eh_template.json"
        meta = json.loads(path.read_text())
        meta["dc_load"]["spec"]["critical_share"] = share
        path.write_text(json.dumps(meta))
        config = json.loads((d / "island_config.json").read_text())
        scenario = config["requirements"]["scenarios"][0]
        config["requirements"]["fuel_autonomy_h"] = {
            "value": 24.0,
            "source": "assumed",
        }
        (d / "island_config.json").write_text(json.dumps(config))
        facts = {"critical_loads": ["it_load"], "missing": {}}
        facts["fuel"] = {"status": "row", "unchecked": [], "buses": {}}
        condition = "optimal" if status == "ok" else status
        variant = {"status": status, "condition": condition, "facts": facts}
        (d / "campus_electrical" / "island_study.json").write_text(
            json.dumps({"variants": {scenario: variant}})
        )
        got = GR._rows(GR.G.grid_readiness(d, n, GR.PROFILE))
        return got[f"ride_through:{scenario}"], got["fuel_on_site"], got["grid_former"]

    ride, fuel, former = rows(0.8, "ok")
    assert ride["verdict"] == fuel["verdict"] == former["verdict"] == "pass"
    ride, fuel, former = rows(0.75, "ok")
    assert former["verdict"] == "pass"  # it reads no load
    for row in (ride, fuel):
        assert (row["verdict"], row["project_value"]) == ("unknown", "not decided")
        assert row["note"].startswith("Not decided. The critical bus carries less")
        assert row["note"].endswith("then run the island study again.")
    assert rows(0.75, "infeasible")[0]["verdict"] == "fail"  # a fail stays a fail


def test_a_typed_share_and_the_curtailable_share_hold_the_load_once():
    from pydantic import ValidationError

    preset = {**T.dc_load_preset(SINGLE), "critical_share": 0.8}
    DataCentreLoadSpec.model_validate({**preset, "curtailable_share": 0.2})
    with pytest.raises(
        ValidationError, match=r"critical_share \+ curtailable_share must be"
    ):
        DataCentreLoadSpec.model_validate({**preset, "curtailable_share": 0.25})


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


def test_a_kept_share_accepts_the_lowest_pue_that_holds_the_losses(client, project):
    """A PUE of exactly 1 + the losses, which a new set-up accepts too."""
    name, _ctx = project(curtailable=0.25, loss=0.1)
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
