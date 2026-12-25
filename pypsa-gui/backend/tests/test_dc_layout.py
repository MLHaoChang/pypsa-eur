"""DC 14 S1: the campus layout as deployment units, its load split and the
transformer-rating check (``services.dc_layout``), and its pass-through to the
``dc_load`` marker. GK A (47) plan GO, conditions S1-1 to S1-5.

Tolerances are pinned as literals (1e-9), never the module's own constant.
"""

from __future__ import annotations

import hashlib
import json

import numpy as np
import pytest

import project_templates.eh_templates as T
from services import dc_layout as L
from services.dc_assumed import assumed_fields
from services.dc_load_profile import DcLoadError

DC = ["eh_datacenter", "eh_datacenter_staged"]


def _layout(**kw) -> L.DcLayoutSpec:
    return L.DcLayoutSpec.model_validate(kw)


def _close(a, b) -> bool:
    return np.allclose(np.asarray(a, float), np.asarray(b, float), rtol=0, atol=1e-12)


# ── conservation (S1-4: the expected total comes from the inputs) ────────────


@pytest.mark.parametrize(
    "layout",
    [
        {},
        {
            "du_count": 3,
            "shares": {"core_share": 0.3, "chiller_share": 0.5, "mech_share": 0.5},
        },
        {
            "classes": {"compute": {}, "support": {}},
            "core": {"classes": {"support": {}, "chillers": {}}},
        },
        {"shares": {"core_share": 1.0}},
        {"shares": {"core_share": 0.0, "chiller_share": 0.0, "mech_share": 0.0}},
    ],
)
@pytest.mark.parametrize("n_du", [1, 7])
def test_the_split_conserves_every_hour(layout, n_du):
    rng = np.random.default_rng(4)
    it, nonit, office = (
        rng.uniform(0, 50, 48),
        rng.uniform(0, 20, 48),
        rng.uniform(0, 2, 48),
    )
    parts = L.split(_layout(**layout), n_du, it, nonit, office)
    total = np.sum(list(parts.values()), axis=0)
    assert np.max(np.abs(total - (it + nonit + office))) <= 1e-9


def test_each_split_load_is_its_share_of_one_source_and_core_support_keeps_two():
    """Offices and cooling peak in different hours: core support's rated demand
    is the sum of its two loads' peaks; one merged load would peak lower."""
    it = np.array([10.0, 10.0, 10.0])
    nonit = np.array([1.0, 20.0, 1.0])
    office = np.array([3.0, 0.0, 0.0])
    parts = L.split(_layout(), 2, it, nonit, office)
    for src, series in (("it_load", it), ("cooling", nonit), ("offices", office)):
        peaks = sum(np.max(p) for (u, c, s), p in parts.items() if s == src)
        assert abs(peaks - np.max(series)) <= 1e-9, src
    core_support = L.demands(parts)[("core", "support")]
    # (1 − mech 0.25) × core 0.10 × 20 + offices 3; merged, the peak would be max(3.075, 1.5).
    assert abs(core_support - 4.5) <= 1e-9


# ── whole-dict mapping against hand-written splits (ruling #1767) ────────────


def test_the_split_maps_whole_with_a_zero_share():
    layout = _layout(
        shares={"core_share": 0.1, "chiller_share": 0.0, "mech_share": 0.25}
    )
    got = L.split(layout, 2, [4.0, 8.0], [10.0, 20.0], [1.0, 0.0])
    want = {
        ("du01", "compute", "it_load"): [2.0, 4.0],
        ("du01", "support", "cooling"): [3.375, 6.75],
        ("du01", "chillers", "cooling"): [0.0, 0.0],
        ("du01", "mechanical", "cooling"): [1.125, 2.25],
        ("du02", "compute", "it_load"): [2.0, 4.0],
        ("du02", "support", "cooling"): [3.375, 6.75],
        ("du02", "chillers", "cooling"): [0.0, 0.0],
        ("du02", "mechanical", "cooling"): [1.125, 2.25],
        ("core", "support", "cooling"): [0.75, 1.5],
        ("core", "mechanical", "cooling"): [0.25, 0.5],
        ("core", "support", "offices"): [1.0, 0.0],
    }
    assert set(got) == set(want)
    for k, v in want.items():
        assert _close(got[k], v), k


def test_the_core_carries_its_chiller_share_on_support():
    """GK A (47) option (a): core support = (1 − mech_share) × core_share × NONIT."""
    got = L.split(_layout(), 1, [2.0], [10.0], [1.0])
    want = {
        ("du01", "compute", "it_load"): [2.0],
        ("du01", "support", "cooling"): [0.9],
        ("du01", "chillers", "cooling"): [5.85],
        ("du01", "mechanical", "cooling"): [2.25],
        ("core", "support", "cooling"): [0.75],
        ("core", "mechanical", "cooling"): [0.25],
        ("core", "support", "offices"): [1.0],
    }
    assert set(got) == set(want)
    for k, v in want.items():
        assert _close(got[k], v), k


def _hand_case() -> L.Resolved:
    """Two entered DUs, an entered compute count, a zero chiller share; the
    other counts derived from the class peaks."""
    layout = _layout(
        du_count=2,
        classes={
            "compute": {"count": 2},
            "support": {},
            "chillers": {},
            "mechanical": {},
        },
        shares={"core_share": 0.1, "chiller_share": 0.0, "mech_share": 0.25},
    )
    return layout, L.resolve(layout, 16.0, [6.0, 8.0], [10.0, 20.0], [1.0, 0.0])


def test_the_marker_layout_block_maps_whole():
    _, r = _hand_case()
    assert r.block() == {
        "du_count": 2,
        "du_count_source": "entered",
        "units": ["du01", "du02"],
        "du": {
            "compute": {"count": 2, "count_source": "entered", "demand_mw": 4.0},
            "support": {"count": 4, "count_source": "derived", "demand_mw": 6.75},
            "chillers": {"count": 1, "count_source": "derived", "demand_mw": 0.0},
            "mechanical": {"count": 2, "count_source": "derived", "demand_mw": 2.25},
        },
        "core": {
            "support": {"count": 2, "count_source": "derived", "demand_mw": 2.5},
            "mechanical": {"count": 1, "count_source": "derived", "demand_mw": 0.5},
        },
    }


def test_the_layout_ledger_rows_map_whole():
    layout, r = _hand_case()
    assert L.ledger_rows(layout, r, 16.0) == [
        (
            "deployment units",
            "2 units of 8.000 MW IT at build-out (as entered)",
            "layout_units",
        ),
        (
            "DU compute transformers",
            "2 × 4 MVA (as entered; class peak 4.000 MW), LV 0.48 kV, 6 % impedance",
            "layout_class",
        ),
        (
            "DU support transformers",
            "4 × 2 MVA (derived; class peak 6.750 MW), LV 0.415 kV, 6 % impedance",
            "layout_class",
        ),
        (
            "DU chillers transformers",
            "1 × 4 MVA (derived; class peak 0.000 MW), LV 4.16 kV, 6 % impedance",
            "layout_class",
        ),
        (
            "DU mechanical transformers",
            "2 × 1.5 MVA (derived; class peak 2.250 MW), LV 0.415 kV, 5 % impedance",
            "layout_class",
        ),
        (
            "core support transformers",
            "2 × 2 MVA (derived; class peak 2.500 MW), LV 0.415 kV, 6 % impedance",
            "layout_class",
        ),
        (
            "core mechanical transformers",
            "1 × 1.5 MVA (derived; class peak 0.500 MW), LV 0.415 kV, 5 % impedance",
            "layout_class",
        ),
        (
            "layout shares",
            "core unit 0.1 of non-IT; in each unit chillers 0, mechanical 0.25, "
            "support the remainder; offices on core support",
            "layout_shares",
        ),
        ("unit feeders", "one MV radial cable per unit, 0.3 km", "layout_feeder"),
    ]


def test_class_shares_map_whole():
    sh = L.DcSharesSpec(chiller_share=0.6, mech_share=0.3)
    assert L.class_shares(L.DU_CLASSES, sh) == {
        "chillers": 0.6,
        "mechanical": 0.3,
        "support": pytest.approx(0.1, abs=1e-12),
    }
    assert L.class_shares(("support", "mechanical"), sh) == {
        "mechanical": 0.3,
        "support": 0.7,
    }
    assert L.class_shares(("support",), sh) == {"support": 1.0}


# ── shares ───────────────────────────────────────────────────────────────────


def test_chiller_and_mech_shares_summing_to_one_leave_support_a_zero_row():
    layout = _layout(shares={"chiller_share": 0.75, "mech_share": 0.25})
    parts = L.split(layout, 1, [1.0], [8.0], [0.0])
    assert _close(parts[("du01", "support", "cooling")], [0.0])
    _layout(shares={"chiller_share": 0.75, "mech_share": 0.25 + 0.9e-9})


def test_chiller_and_mech_shares_above_one_are_refused():
    with pytest.raises(ValueError, match="chiller_share \\+ mech_share"):
        _layout(shares={"chiller_share": 0.75, "mech_share": 0.25 + 1.1e-9})


@pytest.mark.parametrize(
    "body, field",
    [
        (
            {"shares": {"chiller_share": 0.8, "mech_share": 0.3}},
            "dc_load.layout.shares",
        ),
        ({"shares": {"core_share": -0.1}}, "dc_load.layout.shares.core_share"),
        ({"shares": {"mech_share": 1.2}}, "dc_load.layout.shares.mech_share"),
        ({"du_count": 0}, "dc_load.layout.du_count"),
        ({"du_count": 100}, "dc_load.layout.du_count"),
        ({"du_count": 3, "du_it_mw": 5}, "dc_load.layout"),
        ({"du_it_mw": 0.2}, "dc_load.layout.du_count"),
        ({"classes": {"compute": {}, "support": {}, "pumps": {}}}, "dc_load.layout"),
        ({"classes": {"compute": {}}}, "dc_load.layout"),
        (
            {"classes": {"compute": {"mva": 0}, "support": {}}},
            "dc_load.layout.classes.compute.mva",
        ),
        (
            {"classes": {"compute": {"count": 0}, "support": {}}},
            "dc_load.layout.classes.compute.count",
        ),
        ({"core": {"classes": {"compute": {}, "support": {}}}}, "dc_load.layout.core"),
        ({"core": {"classes": {"mechanical": {}}}}, "dc_load.layout.core"),
        ({"feeder": {"length_km": 0}}, "dc_load.layout.feeder.length_km"),
        ({"bogus": 1}, "dc_load.layout.bogus"),
    ],
)
def test_a_bad_layout_is_refused_naming_its_field(body, field):
    with pytest.raises(DcLoadError) as exc:
        T.dc_load_spec("eh_datacenter", {"layout": body})
    assert exc.value.field == field


# ── the rating check at its exact boundary (owner C6) ────────────────────────


def _chillers_only(count: int | None = 1, **kw) -> L.DcLayoutSpec:
    """One DU whose whole non-IT is on a 1 × 4 MVA chillers group (cap 3.8 MW)."""
    return _layout(
        du_count=1,
        classes={"compute": {}, "support": {}, "chillers": {"count": count}},
        shares={"core_share": 0.0, "chiller_share": 1.0, "mech_share": 0.0},
        **kw,
    )


def test_a_class_peak_at_its_rating_is_accepted():
    r = L.resolve(_chillers_only(), 1.0, [1.0], [3.8 + 0.9e-9], [0.0])
    assert r.du["chillers"].count == 1 and not r.du["chillers"].derived


def test_a_class_peak_above_its_rating_is_refused_naming_unit_and_class():
    with pytest.raises(L.DcLayoutError) as exc:
        L.resolve(_chillers_only(), 1.0, [1.0], [3.8 + 1.1e-9], [0.0])
    assert exc.value.field == "dc_load.layout.classes.chillers.count"
    assert "chillers in the deployment unit (du01)" in str(exc.value)
    assert "1 × 4 MVA × 0.95 = 3.800 MW" in str(exc.value)


def test_every_failing_class_is_named():
    layout = _layout(
        du_count=3,
        classes={"compute": {"count": 1}, "support": {}},
        core={"classes": {"support": {"count": 1}}},
    )
    with pytest.raises(L.DcLayoutError) as exc:
        L.resolve(layout, 30.0, [30.0], [3.0], [2.0])
    msg = str(exc.value)
    assert "compute in each of the 3 deployment units (du01–du03)" in msg
    assert "support in the core unit" in msg
    assert exc.value.field == "dc_load.layout.classes.compute.count"


# ── derived counts (S1-1, S1-2) ──────────────────────────────────────────────


@pytest.mark.parametrize("k", [1, 2, 3, 7, 13, 99])
def test_a_derived_class_count_at_an_exact_multiple_is_that_multiple(k):
    demand = k * 4.0 * 0.95
    r = L.resolve(_chillers_only(None), 1.0, [1.0], [demand], [0.0])
    assert r.du["chillers"].count == k and r.du["chillers"].derived
    # Resolve-then-check: entering the derived count is accepted.
    L.resolve(_chillers_only(k), 1.0, [1.0], [demand], [0.0])
    # One step above takes one more.
    if k < 99:
        above = L.resolve(_chillers_only(None), 1.0, [1.0], [demand + 1.1e-9], [0.0])
        assert above.du["chillers"].count == k + 1


def test_a_derived_count_above_99_is_refused_naming_the_class():
    layout = _layout(
        du_count=1,
        classes={"compute": {}, "support": {}, "chillers": {"mva": 0.01}},
        shares={"core_share": 0.0, "chiller_share": 1.0, "mech_share": 0.0},
    )
    with pytest.raises(L.DcLayoutError) as exc:
        L.resolve(layout, 1.0, [1.0], [3.8], [0.0])
    assert exc.value.field == "dc_load.layout.classes.chillers.count"
    assert "chillers in the deployment unit (du01)" in str(exc.value)


@pytest.mark.parametrize("k", [1, 3, 5, 11])
def test_du_count_from_the_compute_group_at_an_exact_multiple(k):
    it_mw = k * 2 * 4.0 * 0.95
    layout = _layout(classes={"compute": {"count": 2}, "support": {}})
    assert L.du_count(layout, it_mw) == (k, "compute group")
    assert L.du_count(_layout(), it_mw) == (k, "compute group")
    # IT at the boundary passes the entered compute group.
    r = L.resolve(layout, it_mw, [it_mw], [0.0], [0.0])
    assert r.du_count == k and r.du["compute"].count == 2
    assert L.du_count(layout, it_mw + 1.1e-9)[0] == k + 1


@pytest.mark.parametrize("k", [1, 3, 5, 11])
def test_du_count_from_du_it_mw_at_an_exact_multiple(k):
    it_mw = k * 2.7
    layout = _layout(du_it_mw=2.7, classes={"compute": {"count": 1}, "support": {}})
    assert L.du_count(layout, it_mw) == (k, "du_it_mw")
    r = L.resolve(layout, it_mw, [it_mw], [0.0], [0.0])
    assert r.du_count == k
    assert L.du_count(layout, it_mw + 1.1e-9)[0] == k + 1


def test_an_entered_du_count_is_kept():
    assert L.du_count(_layout(du_count=4), 1000.0) == (4, "entered")


def test_the_sizing_pf_is_the_campus_draft_s():
    from gridspine.producers.campus import SIZING_PF

    assert L.SIZING_PF == SIZING_PF == 0.95


# ── the templates (S1-1, S1-3) ───────────────────────────────────────────────


@pytest.mark.parametrize("tid", DC)
def test_the_default_layout_is_accepted_at_the_template_defaults(tid):
    spec = T.dc_load_spec(tid, {"layout": {}})
    block = T.dc_load_meta(tid, spec)["layout"]
    assert block["du_count"] == 5 and block["du_count_source"] == "compute group"
    assert block["units"] == ["du01", "du02", "du03", "du04", "du05"]
    assert {
        r["count_source"] for d in (block["du"], block["core"]) for r in d.values()
    } == {"derived"}


@pytest.mark.parametrize("tid", DC)
def test_the_default_layout_is_accepted_at_pue_2(tid):
    """At PUE 2.0 the counts not entered grow to fit. The staged template goes
    through create; the single-year template's own peak check refuses PUE 2.0
    before the layout is read, so its built network is resolved directly.
    A typed share of the facility load grows with PUE, and the compute peak per
    DU with it; without one the compute follows the IT MW, which does not (E6-04)."""
    typed = {"layout": {}, "critical_share": 0.8}
    if tid == "eh_datacenter_staged":
        r = T.dc_load_spec(tid, {**typed, "pue_at_design": 2.0})._layout_resolved
        free = T.dc_load_spec(tid, {"layout": {}, "pue_at_design": 2.0})
        at_13 = T.dc_load_spec(tid, {"layout": {}})
        assert free._layout_resolved.du["compute"].demand_mw == pytest.approx(
            at_13._layout_resolved.du["compute"].demand_mw
        )
    else:
        spec = T.dc_load_spec(tid, typed).model_copy(update={"pue_at_design": 2.0})
        r = T._resolve_layout(spec, T.BUILDERS[tid](load_spec=spec))
    lower = T.dc_load_spec(tid, typed)._layout_resolved
    assert r.du["compute"].demand_mw > lower.du["compute"].demand_mw
    mva = {"compute": 4.0, "support": 2.0, "chillers": 4.0, "mechanical": 1.5}
    for rows in (r.du, r.core):
        for cls, row in rows.items():
            assert (
                row.derived and row.demand_mw <= row.count * mva[cls] * 0.95 + 1e-9
            ), cls


def test_an_entered_count_below_its_peak_is_refused_at_create():
    body = {
        "layout": {
            "du_count": 5,
            "classes": {
                "compute": {"count": 1},
                "support": {},
                "chillers": {},
                "mechanical": {},
            },
        }
    }
    with pytest.raises(DcLoadError) as exc:
        T.dc_load_spec("eh_datacenter", body)
    assert exc.value.field == "dc_load.layout.classes.compute.count"
    assert "compute in each of the 5 deployment units (du01–du05)" in str(exc.value)


@pytest.mark.parametrize("missing", T.LAYOUT_SOURCES)
def test_a_missing_series_is_refused_by_name(missing):
    spec = T.dc_load_spec("eh_datacenter", {"layout": {}})
    n = T.BUILDERS["eh_datacenter"](load_spec=spec)
    n.loads_t.p_set = n.loads_t.p_set.drop(columns=[missing])
    with pytest.raises(DcLoadError) as exc:
        T._resolve_layout(spec, n)
    assert exc.value.field == "dc_load.layout" and missing in str(exc.value)


def test_the_layout_ledger_rows():
    spec = T.dc_load_spec("eh_datacenter", {"layout": {}})
    rows = {r["item"]: r for r in T.dc_load_meta("eh_datacenter", spec)["ledger"]}
    assert rows["core has no chillers class"]["value"] == (
        "its chillers share 0.65 is carried on core support"
    )
    assert rows["core support transformers"]["value"].startswith("2 × 2 MVA (derived; ")
    assert rows["deployment units"]["value"].startswith(
        "5 units of 7.200 MW IT at build-out"
    )
    assert {rows[k]["source"] for k in rows} == {"assumed"}
    assert "unit feeders" in rows and "layout shares" in rows


def test_a_meta_block_for_an_unresolved_layout_is_refused():
    spec = T.dc_load_spec("eh_datacenter", {"layout": {}}).model_copy()
    spec._layout_resolved = None
    with pytest.raises(ValueError, match="resolve the layout"):
        T.dc_load_meta("eh_datacenter", spec)


# ── no layout: byte-identical to master (S1-5, ruling #1773 W1) ──────────────

#: sha256 of json.dumps(dc_load_meta(...), sort_keys=True, ensure_ascii=False),
#: taken on master 2410bb08 for a create with an empty dc_load body.
_MASTER_MARKER = {
    "eh_datacenter": "51f9d650b0675ce3614d2b700a0ab2773f9d9abb7572987ba629cce53d66dcf5",
    "eh_datacenter_staged": "6dc8cacd2bd3f29d93cc52aa8f86fd015d5891ddee16a31b0c23fdbf7d880fbd",
}
_MASTER_LEDGER = [
    "AI workload steps",
    "checkpoints",
    "oscillation",
    "idle hours",
    "PUE",
    "power architecture",
    "PUE boundary",
    "ambient temperature",
    "load split",
    "rack density",
]


@pytest.mark.parametrize("tid", DC)
@pytest.mark.parametrize("body", [{}, {"layout": None}])
def test_a_marker_without_a_layout_is_byte_identical_to_master(tid, body):
    """With the share typed as the template's was then (E6-04 made it follow the IT load)."""
    stored = {**body, "architecture": "ac", "critical_share": 0.75}
    block = T.dc_load_meta(tid, T.dc_load_spec(tid, stored), assumed_fields(body))
    raw = json.dumps(block, sort_keys=True, ensure_ascii=False).encode()
    assert hashlib.sha256(raw).hexdigest() == _MASTER_MARKER[tid]
    extra = ["project start"] if tid == "eh_datacenter_staged" else []
    assert [r["item"] for r in block["ledger"]] == _MASTER_LEDGER + extra
    assert "layout" not in block and "layout" not in block["spec"]


# ── through the routes: create, then an update re-checks the stored layout ───


def test_a_created_layout_is_stored_and_rechecked_on_update(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from tests.test_dc_load_update import _make, _marker

    body = {
        "layout": {"du_count": 5, "classes": {"compute": {"count": 2}, "support": {}}},
        "critical_share": 0.8,  # typed, so the compute's load follows the PUE
    }
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_layout", body)
    marker = _marker(client, name)
    assert marker["spec"]["layout"]["du_count"] == 5
    assert marker["layout"]["du"]["compute"] == {
        "count": 2,
        "count_source": "entered",
        "demand_mw": pytest.approx(6.898756 * 0.8 / 0.75, abs=1e-6),
    }
    # A PUE raise lifts it_load past the entered 2 × 4 MVA compute group.
    r = client.put(
        f"/api/campus-electrical/{name}/dc-load", json={"pue_at_design": 1.5}
    )
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["field"] == "dc_load.layout.classes.compute.count"
    assert _marker(client, name) == marker


# ── edges the mutant run found untested ───────────────────────────────────────


def test_99_derived_units_are_accepted_and_100_refused():
    assert L.du_count(_layout(), 99 * 2 * 4.0 * 0.95) == (99, "compute group")
    with pytest.raises(L.DcLayoutError) as exc:
        L.du_count(_layout(), 99 * 2 * 4.0 * 0.95 + 1.1e-9)
    assert (
        exc.value.field == "dc_load.layout.du_count"
        and "needs more than 99 deployment units" in str(exc.value)
    )


def test_a_refused_group_states_its_whole_rating():
    layout = _layout(du_count=1, classes={"compute": {"count": 2}, "support": {}})
    with pytest.raises(L.DcLayoutError) as exc:
        L.resolve(layout, 8.0, [8.0], [0.0], [0.0])
    assert (
        "compute in the deployment unit (du01): peak 8.000 MW is above 2 × 4 MVA × 0.95 = 7.600 MW"
        in str(exc.value)
    )


def test_a_split_over_no_units_is_refused():
    with pytest.raises(L.DcLayoutError) as exc:
        L.split(_layout(), 0, [1.0], [1.0], [1.0])
    assert exc.value.field == "dc_load.layout.du_count"


# ── GK A (47) review of #2461: R1–R3 and the NaN guard ───────────────────────


@pytest.mark.parametrize(
    "demand, group", [(1e300, 1.0), (1.0, 1e-300), (float("inf"), 1.0)]
)
def test_a_count_beyond_99_groups_is_refused_at_once(demand, group):
    import time

    t0 = time.perf_counter()
    assert L.fit_count(demand, group) == 100
    assert time.perf_counter() - t0 < 0.5


def test_a_tiny_rating_or_a_huge_peak_refuses_promptly():
    import time

    tiny = _layout(
        du_count=1,
        classes={"compute": {}, "support": {}, "chillers": {"mva": 1e-300}},
        shares={"core_share": 0.0, "chiller_share": 1.0, "mech_share": 0.0},
    )
    for layout, nonit in ((tiny, 1.0), (_chillers_only(None), 1e300)):
        t0 = time.perf_counter()
        with pytest.raises(L.DcLayoutError, match="more than 99 transformers"):
            L.resolve(layout, 1.0, [1.0], [nonit], [0.0])
        assert time.perf_counter() - t0 < 0.5
    t0 = time.perf_counter()
    with pytest.raises(L.DcLayoutError, match="more than 99 deployment units"):
        L.du_count(_layout(du_it_mw=1e-300), 1.0)
    assert time.perf_counter() - t0 < 0.5


def test_no_split_load_is_negative_at_the_share_tolerance():
    layout = _layout(shares={"chiller_share": 0.75, "mech_share": 0.25 + 0.9e-9})
    parts = L.split(layout, 3, [5.0, 6.0], [7.0, 9.0], [1.0, 2.0])
    assert min(float(np.min(p)) for p in parts.values()) >= 0.0
    assert _close(parts[("du01", "support", "cooling")], [0.0, 0.0])


def test_fit_count_at_the_tolerance_point():
    """A demand exactly one tolerance above a whole number of groups still fits it."""
    assert L.fit_count(1.0 + 1e-9, 1.0) == 1
    assert L.fit_count(2.0 + 1e-9, 1.0) == 2
    assert L.fit_count(2.0 + 1.1e-9, 1.0) == 3


def test_an_entered_group_accepts_a_peak_exactly_one_tolerance_above_its_rating():
    r = L.resolve(_chillers_only(), 1.0, [1.0], [4.0 * 0.95 + 1e-9], [0.0])
    assert r.du["chillers"].count == 1


def test_a_nan_peak_is_refused_naming_the_class():
    with pytest.raises(L.DcLayoutError) as exc:
        L.resolve(_chillers_only(), 1.0, [1.0], [float("nan")], [0.0])
    # The NaN non-IT reaches support (a zero share of it) and chillers: both are named.
    assert exc.value.field == "dc_load.layout.classes.support.count"
    for cls in ("support", "chillers"):
        assert f"{cls} in the deployment unit (du01): the peak is not a number" in str(
            exc.value
        )


def test_fit_count_refuses_a_nan_and_cuts_above_99_groups():
    """A NaN ratio refuses (never ``math.ceil(nan)``); 99 groups still fit, and
    anything above returns 100, which every caller refuses."""
    assert L.fit_count(float("nan"), 1.0) == 100
    assert L.fit_count(99.0, 1.0) == 99
    assert L.fit_count(99.5, 1.0) == 100
    assert L.fit_count(1e6, 1.0) == 100
