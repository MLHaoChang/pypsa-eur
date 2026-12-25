# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""LG-13c: three readers no longer take a refused outage basis as data.

LG-13b made every adequacy engine refuse an outage-rate basis outside
FOR / EFORd through ``occurrence.basis_refusal``. Three readers still read
such a rate as a forced-outage ``q`` or as usable data:

- the class-B sweep built a forced-outage contingency for the Link;
- the grid-risk island and N-1 lines priced the Link's rate as ``q``;
- the readiness scan counted the asset as having outage data.

GK A (63) triage: per-case refusal by name. The Link builds no contingency
and no figure, and each reader names the Link and the basis on its own list,
never as "no outage data". FOR, EFORd and unset read exactly as on master.
"""

from __future__ import annotations

import hashlib
import json
import types

import pandas as pd
import pypsa
import pytest

from services.adequacy import sweep as S
from services.adequacy.occurrence import BASIS_REFUSAL_HINT

REFUSED = ["EAF", "EUOF", "EFOR"]
USABLE = ["FOR", "EFORd", None]  # None: the basis left unset
Q, MTTR = 0.03, 48.0
VOLL = 3000.0
# Distinct held ΔEUE per Link, so a swapped row changes the literal.
HELD = {"good": 7.0, "bad": 11.0}


def _reason(basis: str, name: str = "bad") -> str:
    """The GK A (63) C1 wording, spelled out (not the helper under test)."""
    return (
        f"{name}: not evaluated: outage-rate basis '{basis}' is not FOR or "
        "EFORd. " + BASIS_REFUSAL_HINT
    )


def _digest(obj) -> str:
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, default=str).encode()
    ).hexdigest()


# ── the class-B sweep ────────────────────────────────────────────────────


def _sweep_net(bases: dict[str, object]) -> pypsa.Network:
    """One generator feeding a load through one Link per ``bases`` entry
    (name → basis, None leaves it unset)."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.add("Carrier", "gas")
    n.add("Bus", "bus_gen", carrier="AC")
    n.add("Bus", "bus_load", carrier="AC")
    n.add("Load", "l", bus="bus_load", p_set=7.0)
    n.add(
        "Generator", "g", bus="bus_gen", carrier="gas", p_nom=20.0, marginal_cost=10.0
    )
    for name, basis in bases.items():
        kw = {} if basis is None else {"outage_rate_basis": basis}
        n.add(
            "Link",
            name,
            bus0="bus_gen",
            bus1="bus_load",
            p_nom=20.0,
            efficiency=1.0,
            outage_rate_value=Q,
            mttr_hours=MTTR,
            **kw,
        )
    return n


@pytest.fixture
def solved(monkeypatch):
    """The contingency solve replaced by a fixed held ΔEUE per Link, and the
    ids it was asked to solve."""
    seen: list[str] = []

    def fake(network, lock, cfg, contingencies, **_kw):
        seen.extend(c["id"] for c in contingencies)
        return {
            "contingencies": {
                c["id"]: {
                    "status": "optimal",
                    "delta_eue_mwh": HELD.get(c["meta"]["name"], 5.0),
                }
                for c in contingencies
            },
            "base_restored": None,
            "base_restore_status": None,
            "aborted": False,
        }

    monkeypatch.setattr(S, "run_contingency_sweep", fake)
    return seen


def _sweep(n):
    return S.run_class_b_sweep(n, None, types.SimpleNamespace(voll=VOLL))


# Master's row for the FOR Link "good" (computed on c7f1842d, GK A (63) C6).
GOOD_ROW_MASTER = {
    "id": "link:good:forced_outage",
    "status": "optimal",
    "delta_eue_mwh": 919.8,
    "full_outage_eue_mwh": 30660.0,
    "failure_mode": {
        "mode_id": "link:good:forced_outage",
        "component_class": "Link",
        "name": "good",
        "failure_class": "B",
        "occurrence_per_year": 5.4750000000000005,
        "occurrence_basis": "FOR",
        "severity_eur": 503999.99999999994,
        "criticality_eur_per_year": 2759400.0,
        "criticality_basis": "annualised",
        "delta_eue_basis": "expected_per_year",
        "full_outage_eue_mwh": 30660.0,
        "horizon_years": 0.00022831050228310502,
        "in_metric_scope": True,
        "engine": "lp_proxy",
        "fidelity": "deterministic_scenario",
        "zero_reason": None,
    },
    "meta": {
        "name": "good",
        "q": 0.03,
        "basis": "FOR",
        "mttr_hours": 48.0,
        "in_metric_scope": True,
    },
}


@pytest.mark.parametrize("basis", REFUSED)
def test_a_refused_link_builds_no_contingency_and_is_named(basis, solved):
    n = _sweep_net({"good": "FOR", "bad": basis})
    assert [c["meta"]["name"] for c in S.class_b_contingencies(n)] == ["good"]
    rows, restore = _sweep(n)
    assert solved == ["link:good:forced_outage"]  # never solved
    assert [r["meta"]["name"] for r in rows] == ["good"]  # no q, no row
    assert restore["basis_refused"] == [
        {"name": "bad", "basis": basis, "reason": _reason(basis)}
    ]
    assert "no outage data" not in json.dumps(restore)


@pytest.mark.parametrize("basis", REFUSED)
def test_a_sweep_whose_only_link_is_refused_still_names_it(basis, solved):
    rows, restore = _sweep(_sweep_net({"bad": basis}))
    assert rows == [] and solved == []
    assert restore == {
        "base_restored": None,
        "base_restore_status": None,
        "aborted": False,
        "basis_refused": [{"name": "bad", "basis": basis, "reason": _reason(basis)}],
    }


def test_a_refused_link_is_not_counted_toward_the_budget(solved):
    bases = {f"ok{i:02d}": "FOR" for i in range(S.MAX_CLASS_B_LINKS)}
    bases["bad"] = "EAF"
    n = _sweep_net(bases)
    assert len(S.class_b_contingencies(n)) == S.MAX_CLASS_B_LINKS
    _rows, restore = _sweep(n)
    assert [r["name"] for r in restore["basis_refused"]] == ["bad"]


def test_the_mixed_network_sweeps_the_for_link_with_masters_row(solved):
    rows, _restore = _sweep(_sweep_net({"good": "FOR", "bad": "EAF"}))
    good = [r for r in rows if r["meta"]["name"] == "good"]
    assert good == [GOOD_ROW_MASTER]


@pytest.mark.parametrize("basis", USABLE)
def test_a_usable_basis_sweeps_as_on_master(basis, solved):
    out = _sweep(_sweep_net({"good": basis, "other": basis}))
    assert "basis_refused" not in out[1]  # GK A (38): the key only when non-empty
    assert _digest(out) == SWEEP_MASTER[str(basis)]


# sha256 of (rows, restore) on master c7f1842d (GK A (63) C2/C6).
SWEEP_MASTER = {
    "FOR": "6355bef175411bc8503c7febca02752bd4b8a190db1b6cb5724978d912bb9cbc",
    "EFORd": "6c1ff639641c421cf3eca5cd3721bb21cb78371b57e82c71b94f4c5c295c7d79",
    "None": "6355bef175411bc8503c7febca02752bd4b8a190db1b6cb5724978d912bb9cbc",
}


# ── the grid-risk island and N-1 lines ───────────────────────────────────


def _risk_net(*, poc=None, trafo=None):
    from tests.test_grid_risk_production import _network

    n = _network()
    for link, basis in (("grid_import", poc), ("site_trafo", trafo)):
        if basis is not None:
            n.links.at[link, "outage_rate_basis"] = basis
    return n


def _risk(n, tmp_path):
    from services.results import grid_risk_production as G
    from tests.test_grid_risk_production import _write_campus

    return G.grid_risk_production(n, campus=_write_campus(tmp_path / "run"))


def _risk_line(out, key):
    return next(ln for ln in out["lines"] if ln["key"] == key)


def _refused_need(link: str, basis: str) -> str:
    return _reason(basis, link)


@pytest.mark.parametrize("basis", REFUSED)
def test_island_with_a_refused_poc_basis_is_not_evaluated(basis, tmp_path):
    isl = _risk_line(_risk(_risk_net(poc=basis), tmp_path), "island")
    assert isl["status"] == "missing" and isl["by_period"] == {}
    assert isl["rows"] == []
    assert isl["missing"] == [_refused_need("grid_import", basis)]
    assert isl["missing_inputs"] == [
        {
            "word": "outage_rate_basis",
            "target": {
                "section": "assets",
                "panel": None,
                "component": "Link",
                "entity": "grid_import",
                "field": "outage_rate_basis",
            },
        }
    ]


@pytest.mark.parametrize("basis", REFUSED)
def test_n_1_with_a_refused_transformer_basis_is_not_evaluated(basis, tmp_path):
    n1 = _risk_line(_risk(_risk_net(trafo=basis), tmp_path), "n_1")
    assert n1["status"] == "missing" and n1["by_period"] == {}
    assert n1["rows"] == []
    assert n1["missing"] == [_refused_need("site_trafo", basis)]
    assert n1["missing_inputs"] == [
        {
            "word": "outage_rate_basis",
            "target": {
                "section": "assets",
                "panel": None,
                "component": "Link",
                "entity": "site_trafo",
                "field": "outage_rate_basis",
            },
        }
    ]


@pytest.mark.parametrize("basis", REFUSED)
def test_a_refused_basis_never_reads_as_a_missing_rate(basis, tmp_path):
    out = _risk(_risk_net(poc=basis, trafo=basis), tmp_path)
    for key in ("island", "n_1"):
        words = [m["word"] for m in _risk_line(out, key)["missing_inputs"]]
        assert "outage_rate_value" not in words and "mttr_hours" not in words


@pytest.mark.parametrize("basis", USABLE)
def test_grid_risk_with_a_usable_basis_reads_as_on_master(basis, tmp_path):
    out = _risk(_risk_net(poc=basis, trafo=basis), tmp_path)
    lines = {ln["key"]: ln for ln in out["lines"]}
    assert _digest(lines["island"]) == RISK_MASTER
    # The N-1 line counts the whole outage since E4-16 (master cut 72 h to the 6 h week that repeats). By hand: the
    # transformer is out for 0.5 % of the year, and its mill makes 4 t/h in 5 of 6 hours.
    n1 = lines["n_1"]
    assert n1["status"] == "ok" and n1["flags"] == []
    assert n1["by_period"]["_"]["t_per_year"] == pytest.approx(
        8760.0 * 0.005 * 4.0 * 5 / 6
    )


# sha256 of the island line on master c7f1842d: one figure for FOR, EFORd and
# unset alike.
RISK_MASTER = "87e8935057c72ce1653f265bb0d313182430617446ae0cd0f54c6797186f504e"


# ── the readiness scan, its card and the setup suggestions ───────────────


def _ready_net(basis) -> pypsa.Network:
    """A thermal generator, an import Link and a non-thermal generator, each
    with a rate and an MTTR, every basis set to ``basis``."""
    n = pypsa.Network()
    n.add("Bus", "site", carrier="AC")
    n.add("Bus", "mainland", carrier="AC")
    kw = {} if basis is None else {"outage_rate_basis": basis}
    n.add(
        "Generator",
        "gas_unit",
        bus="site",
        carrier="gas",
        p_nom=50.0,
        outage_rate_value=0.05,
        mttr_hours=24.0,
        **kw,
    )
    n.add(
        "Generator",
        "pv",
        bus="site",
        carrier="solar",
        p_nom=10.0,
        outage_rate_value=0.01,
        mttr_hours=12.0,
        **kw,
    )
    n.add(
        "Link",
        "tie",
        bus0="mainland",
        bus1="site",
        p_nom=100.0,
        outage_rate_value=0.002,
        mttr_hours=8.0,
        **kw,
    )
    return n


@pytest.mark.parametrize("basis", REFUSED)
def test_readiness_never_counts_a_refused_basis_as_usable(basis):
    from services.adequacy.eh_readiness import outage_scan

    by_class, missing, refused = outage_scan(_ready_net(basis), ["tie"])
    assert by_class == {"Generator": 0, "Link": 0, "StorageUnit": 0}
    assert missing == []  # "enter a rate" is the wrong fix
    assert refused == [
        {"class": "Generator", "name": "gas_unit", "basis": basis},
        {"class": "Generator", "name": "pv", "basis": basis},
        {"class": "Link", "name": "tie", "basis": basis},
    ]


@pytest.mark.parametrize("basis", REFUSED)
def test_the_readiness_card_names_the_refused_basis(basis):
    from services.adequacy.eh_readiness import _outage_units

    card = _outage_units(_ready_net(basis), ["tie"])
    assert card["count"] == 0 and card["missing"] == []
    assert [(r["name"], r["basis"]) for r in card["basis_refused"]] == [
        ("gas_unit", basis),
        ("pv", basis),
        ("tie", basis),
    ]


@pytest.mark.parametrize("basis", REFUSED)
def test_the_setup_chat_suggestion_names_the_basis_not_missing_data(basis):
    from services.adequacy.eh_setup import suggest_eh_setup

    out = suggest_eh_setup(_ready_net(basis))
    sugg = [
        s for s in out["suggestions"] if s["kind"] in ("outage_data", "outage_basis")
    ]
    assert {s["kind"] for s in sugg} == {"outage_basis"}
    named = {s["name"] for s in sugg}
    assert "gas_unit" in named
    for s in sugg:
        assert f"basis '{basis}'" in s["reason"] and s["name"] in s["reason"]
        assert s["action"] is None and s["proposed"] is None
    text = json.dumps(out)
    assert "no usable outage data" not in text and "no outage data" not in text


@pytest.mark.parametrize("basis", USABLE)
def test_readiness_with_a_usable_basis_reads_as_on_master(basis):
    from services.adequacy.eh_readiness import _outage_units, outage_scan
    from services.adequacy.eh_setup import suggest_eh_setup

    n = _ready_net(basis)
    by_class, missing, refused = outage_scan(n, ["tie"])
    assert refused == []
    card = _outage_units(n, ["tie"])
    assert "basis_refused" not in card  # GK A (38): only when non-empty
    assert (
        _digest([by_class, missing, card, suggest_eh_setup(n)])
        == READY_MASTER[str(basis)]
    )


# sha256 of the scan, the card and the setup suggestions on master c7f1842d
# (the scan's first two members: master's 2-tuple).
READY_MASTER = dict.fromkeys(
    ("FOR", "EFORd", "None"),
    "90266df52b0818f353001cbb4263d69da5ff6821963b334a9aaefc80e02cbec0",
)


# ── the sweep's consumers: the FMEA record, the worksheet, the EH report ──


def test_the_fmea_sweep_record_names_the_refused_link(solved, monkeypatch):
    import routers.results as R
    from routers.simulation import _state
    from services.pypsa_service import PyPSAService
    from services.solver_service import SolverConfig

    PyPSAService.set_network(_sweep_net({"good": "FOR", "bad": "EUOF"}))
    _state.pop("fmea_sweep", None)
    _state["solver_config"] = SolverConfig(voll=VOLL)
    _state["status"] = "idle"
    try:
        assert R.post_fmea_sweep(body=R.FmeaSweepRequest())["status"] == "running"
        _state["fmea_sweep"]["thread"].join(timeout=60)
        wire = R.get_fmea_sweep()
        assert wire["status"] == "done"
        assert [r["meta"]["name"] for r in wire["rows"]] == ["good"]
        assert wire["basis_refused"] == [
            {"name": "bad", "basis": "EUOF", "reason": _reason("EUOF")}
        ]
    finally:
        _state.pop("fmea_sweep", None)


def test_a_sweep_record_without_a_refused_link_has_no_key(solved):
    import routers.results as R
    from routers.simulation import _state
    from services.pypsa_service import PyPSAService
    from services.solver_service import SolverConfig

    PyPSAService.set_network(_sweep_net({"good": "FOR"}))
    _state.pop("fmea_sweep", None)
    _state["solver_config"] = SolverConfig(voll=VOLL)
    _state["status"] = "idle"
    try:
        R.post_fmea_sweep(body=R.FmeaSweepRequest())
        _state["fmea_sweep"]["thread"].join(timeout=60)
        assert "basis_refused" not in R.get_fmea_sweep()
    finally:
        _state.pop("fmea_sweep", None)


def _with_unbuilt(n):
    """A second Link with outage data that the solve may build and does not: it costs money and adds nothing."""
    n.add(
        "Link",
        "spare",
        bus0="bus_gen",
        bus1="bus_load",
        p_nom_extendable=True,
        p_nom_max=5.0,
        capital_cost=1e6,
        outage_rate_value=Q,
        mttr_hours=MTTR,
    )
    return n


UNBUILT = {
    "name": "spare",
    "code": "not_built",
    "reason": "the last solve did not build it",
}


def test_the_sweep_record_and_the_worksheet_name_a_link_without_a_size(solved):
    """E4-17: a Link the solve did not build has no row, and the record, both sources of the worksheet and the
    study's note say which and why."""
    import routers.results as R
    from routers.simulation import _state
    from services.adequacy import copt_endpoint as CE
    from services.pypsa_service import PyPSAService
    from services.solver_service import SolverConfig

    n = _with_unbuilt(_sweep_net({"good": "FOR"}))
    n.generators_t.p = pd.DataFrame(7.0, index=n.snapshots, columns=n.generators.index)
    PyPSAService.set_network(n)
    _state.pop("fmea_sweep", None)
    _state["solver_config"] = SolverConfig(voll=VOLL)
    _state["status"] = "idle"
    try:
        R.post_fmea_sweep(body=R.FmeaSweepRequest())
        _state["fmea_sweep"]["thread"].join(timeout=60)
        wire = R.get_fmea_sweep()
    finally:
        _state.pop("fmea_sweep", None)
    assert [r["meta"]["name"] for r in wire["rows"]] == ["good"]
    assert wire["unsized"] == [UNBUILT]
    assert CE._sweep_refused(_record(unsized=[UNBUILT])) == {"sweep_unsized": [UNBUILT]}
    payload = {
        "rows": [
            {
                "mode_id": "link:good:forced_outage",
                "name": "good",
                "criticality_eur_per_year": 1.0,
            }
        ],
        "unsized": [UNBUILT],
    }
    assert CE._study_fmea_modes(payload, 2.0, None)["study_unsized"] == [UNBUILT]
    del payload["unsized"]
    assert "study_unsized" not in CE._study_fmea_modes(payload, 2.0, None)


@pytest.mark.parametrize("fixed", [{"good": "FOR"}, {}])
def test_an_eh_report_names_a_link_without_a_size(stage, fixed):
    n = _with_unbuilt(_sweep_net(fixed))
    n.generators_t.p = pd.DataFrame(7.0, index=n.snapshots, columns=n.generators.index)
    st = _FakeStudy(n)
    stage._stage_fmea_top(st)
    status, payload, note = st.sections["fmea_top"]
    assert status == ("ok" if fixed else "not_established")
    assert payload["unsized"] == [UNBUILT]
    assert ". Nothing to test, because the last solve did not build it: “spare”" in note
    assert "no Link carries occurrence data" not in note


def test_the_readiness_estimate_counts_a_link_that_has_no_size_yet():
    """The study solves before it ranks, so such a Link can still get its own solve: at most base + 1 + 1."""
    from services.adequacy.eh_readiness import _stage_estimate

    def estimate(k, code):
        unsized = [{"name": "spare", "code": code, "reason": "why"}]
        ctx = {"voll_ok": True, "class_b": {"k": k, "error": None, "unsized": unsized}}
        return _stage_estimate("fmea_top", None, None, ctx)

    assert estimate(1, "size_not_known") == estimate(1, "not_built")
    assert estimate(1, "not_built") == (3, "upper_bound", None)
    assert estimate(0, "not_built") == (2, "upper_bound", None)
    assert estimate(1, "no_capacity") == (2, "exact", None)
    assert estimate(0, "no_capacity") == (
        0,
        "exact",
        "no Class-B Link evaluated. Nothing to test, because the capacity is 0 MW: “spare”",
    )


def test_the_readiness_of_a_site_knows_its_link_without_a_size():
    """At most the base, "good" and "spare": three solves, and two on a site whose Links all have a size."""
    from models.energy_hub import default_strong_grid_pack
    from services.adequacy.eh_readiness import eh_readiness

    def ranking(n):
        out = eh_readiness(
            n,
            default_strong_grid_pack(),
            budget_solves=30,
            voll=VOLL,
            stages=["apply_pack", "ens_solve", "fmea_top"],
        )
        (row,) = [r for r in out["stages"] if r["stage"] == "fmea_top"]
        return row["solves"]

    n = _sweep_net({"good": "FOR"})
    assert ranking(_with_unbuilt(n.copy())) == ranking(n) + 1


def _record(**extra):
    return {
        "status": "done",
        "rows": [],
        "error": None,
        "base_restored": True,
        "base_restore_status": "not_needed",
        **extra,
    }


def test_the_worksheet_carries_the_refused_links(monkeypatch):
    import threading

    from services.adequacy import copt_endpoint as CE
    from services.solver_service import SolverConfig

    lock = threading.RLock()
    refused = [{"name": "bad", "basis": "EFOR", "reason": _reason("EFOR")}]
    n = _sweep_net({"bad": "EFOR"})
    cfg = SolverConfig(voll=VOLL)
    out = CE._live_fmea_modes(n, cfg, _record(basis_refused=refused), lambda: lock)
    assert out["sweep_basis_refused"] == refused
    assert "sweep_basis_refused" not in CE._live_fmea_modes(
        n, cfg, _record(), lambda: lock
    )
    # No row at all keeps master's "nothing to show" (204): the sweep record
    # (GET /fmea_sweep) still names the Link.
    monkeypatch.setattr(CE, "build_copt_payload", lambda *_a, **_k: None)
    assert (
        CE._live_fmea_modes(n, cfg, _record(basis_refused=refused), lambda: lock)
        is None
    )


class _FakeStudy:
    """The members ``_stage_fmea_top`` reads."""

    def __init__(self, n):
        import queue
        import threading

        self.network, self.cfg, self.lock = (
            n,
            types.SimpleNamespace(voll=VOLL, commercial=None),
            None,
        )
        self.pack = types.SimpleNamespace(fmea_top_n=5)
        self.log_queue, self.stop_event = queue.Queue(), threading.Event()
        self.solves, self.aborted, self.sections, self.marks = 0, False, {}, []

    def remaining(self):
        return 100

    def mark(self, stage, status, *, note=None, solves_charged=0):
        self.marks.append((stage, status, note))


@pytest.fixture
def stage(monkeypatch, solved):
    from services.adequacy import eh_study as E

    monkeypatch.setattr(E, "_class_a_block", lambda *_a: {})
    monkeypatch.setattr(E, "_closed_import_links", lambda *_a: [])
    return E


@pytest.mark.parametrize("basis", REFUSED)
def test_the_eh_report_names_the_refused_link(stage, basis):
    st = _FakeStudy(_sweep_net({"good": "FOR", "bad": basis}))
    stage._stage_fmea_top(st)
    status, payload, note = st.sections["fmea_top"]
    assert status == "ok" and payload["k_links"] == 1
    assert [r["name"] for r in payload["rows"]] == ["good"]
    assert payload["basis_refused"] == [
        {"name": "bad", "basis": basis, "reason": _reason(basis)}
    ]
    assert f"bad: not evaluated: outage-rate basis '{basis}'" in note


def test_an_eh_report_whose_only_link_is_refused_names_it(stage):
    st = _FakeStudy(_sweep_net({"bad": "EAF"}))
    stage._stage_fmea_top(st)
    status, payload, note = st.sections["fmea_top"]
    assert status == "not_established" and payload["rows"] == []
    assert [r["name"] for r in payload["basis_refused"]] == ["bad"]
    assert (
        "bad: not evaluated: outage-rate basis 'EAF'" in note
        and "no Link carries occurrence data" not in note
    )


def test_an_eh_report_without_a_refused_link_has_no_key(stage):
    st = _FakeStudy(_sweep_net({"good": "FOR"}))
    stage._stage_fmea_top(st)
    _status, payload, note = st.sections["fmea_top"]
    assert "basis_refused" not in payload and "not evaluated" not in note


# ── the readiness checklist ──────────────────────────────────────────────


def test_the_readiness_checklist_names_the_refused_basis():
    from services.flow_service import OUTAGE_BASIS_CODE, _readiness_items

    r = {
        "archetype": "off_grid",
        "critical_buses": ["site"],
        "outage_units": {
            "count": 0,
            "by_class": {},
            "missing": [],
            "basis_refused": [
                {"class": "Generator", "name": "gas_unit", "basis": "EAF"}
            ],
        },
    }
    items = [
        i
        for i in _readiness_items(r, voll_noted=False)
        if i["code"] in (OUTAGE_BASIS_CODE, "eh_outage_data_missing")
    ]
    assert [i["code"] for i in items] == [OUTAGE_BASIS_CODE]
    assert "gas_unit: not evaluated: outage-rate basis 'EAF'" in items[0]["message"]
    assert "no outage data" not in items[0]["message"]


def test_the_study_worksheet_path_carries_the_sweeps_refused_links():
    from services.adequacy.copt_endpoint import _study_fmea_modes

    refused = [{"name": "bad", "basis": "EAF", "reason": _reason("EAF")}]
    payload = {
        "rows": [
            GOOD_ROW_MASTER["failure_mode"]
            | {"delta_eue_mwh": GOOD_ROW_MASTER["delta_eue_mwh"]}
        ],
        "voll_eur_per_mwh": VOLL,
    }
    older = {"finished_at": 1.0}
    out = _study_fmea_modes(payload, 2.0, _record(basis_refused=refused, **older))
    assert out["source"] == "eh_study"
    assert out["sweep_basis_refused"] == refused
    out = _study_fmea_modes(payload, 2.0, _record(**older))
    assert "sweep_basis_refused" not in out and "study_basis_refused" not in out
    out = _study_fmea_modes(payload | {"basis_refused": refused}, 2.0, _record(**older))
    assert out["study_basis_refused"] == refused


# ── review follow-ups: the refusal applies only where the rule applies ──


def test_a_refused_link_with_no_capacity_is_not_named(solved):
    n = _sweep_net({"good": "FOR", "bad": "EAF"})
    n.links.at["bad", "p_nom"] = 0.0
    _rows, restore = _sweep(n)
    assert "basis_refused" not in restore  # never a candidate, as on master


def test_a_refused_transformer_feeding_no_process_unit_stays_not_counted(tmp_path):
    n = _risk_net()
    n.add("Bus", "aux", carrier="AC")
    n.add(
        "Link",
        "aux_trafo",
        bus0="site",
        bus1="aux",
        carrier="AC",
        p_nom=5.0,
        outage_rate_value=0.01,
        mttr_hours=10.0,
        outage_rate_basis="EAF",
    )
    n1 = _risk_line(_risk(n, tmp_path), "n_1")
    assert n1["status"] in ("ok", "partial") and not n1["missing"]
    assert "Not counted: aux_trafo" in n1["basis"]


def test_a_refused_open_tie_is_not_named():
    from services.adequacy.eh_readiness import outage_scan

    n = _ready_net("EAF")
    n.links.at["tie", "p_max_pu"] = 0.0
    _by_class, _missing, refused = outage_scan(n, ["tie"])
    assert [r["name"] for r in refused] == ["gas_unit", "pv"]


def test_the_readiness_estimate_names_the_refused_links_not_missing_data():
    from services.adequacy.eh_readiness import _stage_estimate

    refused = [{"name": "bad", "basis": "EAF", "reason": _reason("EAF")}]
    ctx = {
        "voll_ok": True,
        "class_b": {"k": 0, "error": None, "basis_refused": refused},
    }
    _n, _kind, why = _stage_estimate("fmea_top", None, None, ctx)
    assert (
        "bad: not evaluated: outage-rate basis 'EAF'" in why
        and "no outage data" not in why
    )
    ctx = {"voll_ok": True, "class_b": {"k": 0, "error": None}}
    assert (
        _stage_estimate("fmea_top", None, None, ctx)[2]
        == "no Class-B-eligible Links (no outage data)"
    )


# ── GK A (63) G3 / G5 ────────────────────────────────────────────────────


def test_the_basis_field_the_need_targets_is_a_typed_link_field():
    from services.asset_schema.fields import fields_for

    assert "outage_rate_basis" in {f.key for f in fields_for("Link")}


def _two_trafo_net(second_basis: str):
    """The grid-risk chain with a second site transformer feeding its own
    process unit: one FOR (``site_trafo``), one on ``second_basis``."""
    n = _risk_net(trafo="FOR")
    n.add("Bus", "mill2_bus", carrier="AC")
    n.add(
        "Link",
        "trafo2",
        bus0="site",
        bus1="mill2_bus",
        carrier="AC",
        p_nom=50.0,
        outage_rate_value=0.004,
        mttr_hours=48.0,
        outage_rate_basis=second_basis,
    )
    n.add(
        "Link",
        "mill2",
        bus0="mill2_bus",
        bus1="concentrate",
        carrier="milling",
        p_nom=2.0,
        efficiency=1.0,
    )
    n.links.at["mill2", "eh_process"] = True
    n.links.at["mill2", "eh_role"] = ""
    n.optimize(solver_name="highs")
    return n


def test_n_1_with_one_for_and_one_refused_transformer_gives_no_partial_figure(tmp_path):
    ok = _risk_line(_risk(_two_trafo_net("FOR"), tmp_path / "a"), "n_1")
    assert sorted(r["key"] for r in ok["rows"]) == ["site_trafo", "trafo2"]  # both feed
    n1 = _risk_line(_risk(_two_trafo_net("EAF"), tmp_path / "b"), "n_1")
    assert n1["status"] == "missing" and n1["by_period"] == {}
    assert n1["rows"] == []
    assert n1["missing"] == [_reason("EAF", "trafo2")]


_VOLATILE = ("started_at", "finished_at", "network_revision", "run_id", "run_evidence")


def _evidence(bases):
    import routers.results as R
    from routers.simulation import _state
    from services.pypsa_service import PyPSAService
    from services.run_evidence import _study_result
    from services.solver_service import SolverConfig

    PyPSAService.set_network(_sweep_net(bases))
    _state.pop("fmea_sweep", None)
    _state["solver_config"] = SolverConfig(voll=VOLL)
    _state["status"] = "idle"
    try:
        R.post_fmea_sweep(body=R.FmeaSweepRequest())
        _state["fmea_sweep"]["thread"].join(timeout=60)
        out = _study_result("fmea_sweep", _state["fmea_sweep"])
    finally:
        _state.pop("fmea_sweep", None)
    return {k: v for k, v in out.items() if k not in _VOLATILE}


def test_the_run_evidence_of_a_for_only_sweep_is_masters(solved):
    from services.adequacy import study_rules

    out = _evidence({"good": "FOR", "other": "FOR"})
    # Every new record also names the rules it ran under; all else is master's.
    assert {study_rules.KEY: out.pop(study_rules.KEY)} == study_rules.mark()
    assert _digest(out) == EVIDENCE_MASTER


def test_the_run_evidence_keeps_the_refused_links_verbatim(solved):
    ev = _evidence({"good": "FOR", "bad": "EAF"})
    assert ev["basis_refused"] == [
        {"name": "bad", "basis": "EAF", "reason": _reason("EAF")}
    ]


def test_an_old_record_without_the_key_reads_as_on_master():
    """A stored record from before LG-13c (no ``basis_refused``) reads on
    both worksheet paths with master's keys and bytes."""
    import threading

    from services.adequacy.copt_endpoint import _live_fmea_modes, _study_fmea_modes
    from services.solver_service import SolverConfig

    old = {
        "status": "done",
        "error": None,
        "base_restored": True,
        "base_restore_status": "not_needed",
        "finished_at": 1.0,
        "rows": [
            {
                k: GOOD_ROW_MASTER[k]
                for k in ("id", "status", "delta_eue_mwh", "failure_mode")
            }
        ],
    }
    lock = threading.RLock()
    live = _live_fmea_modes(
        _sweep_net({"good": "FOR"}), SolverConfig(voll=VOLL), old, lambda: lock
    )
    study = _study_fmea_modes(
        {
            "rows": [
                GOOD_ROW_MASTER["failure_mode"]
                | {"delta_eue_mwh": GOOD_ROW_MASTER["delta_eue_mwh"]}
            ],
            "voll_eur_per_mwh": VOLL,
        },
        2.0,
        old,
    )
    live.pop("edited_since_sweep")
    study.pop("edited_since_sweep")
    live.pop(
        "scope"
    )  # what the rows count: worked out on each view, not stored (E7-02)
    assert _digest([live, study]) == OLD_RECORD_MASTER


# sha256 on master c7f1842d (same test, run there).
EVIDENCE_MASTER = "f7fb578846a3480e7653bb75b2855e8b557199cc5ba291f2adc3589b5566fba4"
OLD_RECORD_MASTER = "1a93092c874f6dd1dcc59e433fcb9fab433406fd8c361634131a1a588faa227b"


# ── mutants.py survivors (scripts/coord/mutants.py) ──────────────────────


def _fmea_top_row(n):
    from models.energy_hub import default_strong_grid_pack
    from services.adequacy.eh_readiness import eh_readiness

    out = eh_readiness(
        n,
        default_strong_grid_pack(),
        budget_solves=50,
        stages=["apply_pack", "ens_solve", "fmea_top"],
        voll=VOLL,
    )
    return next(r for r in out["stages"] if r["stage"] == "fmea_top")


def test_readiness_predicts_the_fmea_top_stage_naming_refused_links():
    row = _fmea_top_row(_sweep_net({"bad": "EAF"}))
    assert row["prediction"] == "not_established"
    assert "bad: not evaluated: outage-rate basis 'EAF'" in row["reason"]
    row = _fmea_top_row(_sweep_net({"good": "FOR"}))
    assert "not evaluated" not in (row["reason"] or "")


def test_a_refused_link_beside_a_valid_one_still_predicts_the_sweep_cost():
    from services.adequacy import eh_study as S
    from services.adequacy.eh_readiness import _stage_estimate

    refused = [{"name": "bad", "basis": "EAF", "reason": _reason("EAF")}]
    ctx = {
        "voll_ok": True,
        "class_b": {"k": 2, "error": None, "basis_refused": refused},
    }
    assert _stage_estimate("fmea_top", None, None, ctx) == (
        S.fmea_solve_cost(2),
        "exact",
        None,
    )


def test_an_open_tie_with_a_usable_basis_still_counts():
    from services.adequacy.eh_readiness import outage_scan

    n = _ready_net("FOR")
    n.links.at["tie", "p_max_pu"] = 0.0
    by_class, _missing, refused = outage_scan(n, ["tie"])
    assert by_class["Link"] == 1 and refused == []


def test_an_eh_report_with_no_occurrence_link_reads_as_on_master(stage):
    st = _FakeStudy(_sweep_net({}))
    stage._stage_fmea_top(st)
    status, payload, note = st.sections["fmea_top"]
    assert status == "not_established" and "basis_refused" not in payload
    assert note.endswith("no Class-B-eligible Links (no Link carries occurrence data)")


@pytest.mark.parametrize("status", ["running", "failed"])
def test_an_unfinished_sweep_record_serves_no_refused_list(status):
    from services.adequacy.copt_endpoint import _sweep_fields

    refused = [{"name": "bad", "basis": "EAF", "reason": _reason("EAF")}]
    assert "sweep_basis_refused" not in _sweep_fields(
        _record(basis_refused=refused) | {"status": status}
    )
    assert "sweep_basis_refused" not in _sweep_fields(None)


def _checklist(outage_units):
    from services.flow_service import OUTAGE_BASIS_CODE, _readiness_items

    r = {"archetype": "off_grid", "critical_buses": ["site"]}
    if outage_units is not None:
        r["outage_units"] = outage_units
    return [
        i["message"]
        for i in _readiness_items(r, voll_noted=False)
        if i["code"] == OUTAGE_BASIS_CODE
    ]


@pytest.mark.parametrize(
    "count, head, tail",
    [
        (1, "1 unit has ", "u0: not evaluated"),
        (2, "2 units have ", "u1: not evaluated"),
        (
            5,
            "5 units have ",
            "u4: not evaluated: outage-rate basis 'EAF' is not FOR or EFORd)",
        ),
        (
            6,
            "6 units have ",
            "u4: not evaluated: outage-rate basis 'EAF' is not FOR or EFORd; and 1 more)",
        ),
    ],
)
def test_the_checklist_item_counts_and_caps_the_named_units(count, head, tail):
    refused = [
        {"class": "Generator", "name": f"u{i}", "basis": "EAF"} for i in range(count)
    ]
    (msg,) = _checklist(
        {"count": 0, "by_class": {}, "missing": [], "basis_refused": refused}
    )
    assert msg.startswith(head) and tail in msg
    assert f"u{count}:" not in msg and ("u5:" not in msg)


@pytest.mark.parametrize(
    "units", [None, {"missing": []}, {"missing": [], "basis_refused": None}]
)
def test_a_readiness_payload_without_the_list_has_no_basis_item(units):
    assert _checklist(units) == []


# ── GK A (63) F1: a split storage whose Store carries a refused basis ────


@pytest.mark.parametrize("basis", REFUSED)
def test_a_split_storage_with_a_refused_store_basis_is_named_not_counted(basis):
    from services.adequacy.eh_readiness import outage_scan
    from services.adequacy.eh_setup import suggest_eh_setup
    from tests.test_split_storage_readers import SU, _pair

    _legacy, split = _pair(**SU)
    assert outage_scan(split, [])[0]["StorageUnit"] == 1  # usable as given
    split.stores.at["bess", "outage_rate_value"] = 0.02
    split.stores.at["bess", "mttr_hours"] = 24.0
    split.stores.at["bess", "outage_rate_basis"] = basis
    by_class, _missing, refused = outage_scan(split, [])
    assert by_class["StorageUnit"] == 0
    assert {"class": "StorageUnit", "name": "bess", "basis": basis} in refused
    sugg = [
        s
        for s in suggest_eh_setup(split)["suggestions"]
        if s["kind"] == "outage_basis" and s["name"] == "bess"
    ]
    assert len(sugg) == 1 and f"basis '{basis}'" in sugg[0]["reason"]


def test_the_checklist_counts_past_the_cards_cap():
    """GK A (63) N1: the card keeps 20 names; the item counts every one."""
    from services.adequacy.eh_readiness import _OUTAGE_MISSING_CAP, _outage_units

    n = _ready_net("EAF")
    for i in range(_OUTAGE_MISSING_CAP + 3):
        n.add(
            "Generator",
            f"extra{i:02d}",
            bus="site",
            carrier="gas",
            p_nom=1.0,
            outage_rate_value=0.05,
            mttr_hours=24.0,
            outage_rate_basis="EAF",
        )
    card = _outage_units(n, ["tie"])
    total = _OUTAGE_MISSING_CAP + 6  # gas_unit, pv, tie and the extras
    assert len(card["basis_refused"]) == _OUTAGE_MISSING_CAP
    assert card["basis_refused_total"] == total
    (msg,) = _checklist(card)
    assert msg.startswith(f"{total} units have ") and f"; and {total - 5} more)" in msg
