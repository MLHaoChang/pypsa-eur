# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""DC template coherence 19b: the IT capacity and GPUs a capex line buys.

`linked:it_mw_added@1` (MW) and `linked:gpus_added@1` (units) read the IT kW added in
each period, max(0, stock − the stock before it), on the brownfield base the spec has in
service before the first period (GK B (96) C1–C6). A capex line linked to one books each
period's addition in the year it lands (C4). Every expected value is a literal, never
built from the reader (C2)."""

from __future__ import annotations

import math

import pandas as pd
import pytest

from models import business_case as B
from services.business_case import linked_outputs as L
from services.finance import business_case as bcm
from services.finance.engine import run_case
from tests.test_business_case_engine import PACK, _capex, _ic, _inputs, _line
from tests.test_business_case_linked_outputs import T, _solve, _value

# ── the readers (C1, C2, C3, C5) ─────────────────────────────────────────────


def _dc(tid, phases=None):
    """A built DC network and its solve, the spec's phases replaced by
    `[(cod, it_mw), ...]` when given."""
    from datetime import date

    spec = T.dc_load_spec(tid, {})
    if phases is not None:
        spec = spec.model_copy(
            update={
                "phases": [
                    spec.phases[0].model_copy(update={"cod": date(*c), "it_mw": mw})
                    for c, mw in phases
                ]
            }
        )
    n = T.BUILDERS[tid](load_spec=spec)
    n.generators_t.p = pd.DataFrame(0.0, index=n.snapshots, columns=n.generators.index)
    return n, _solve(n, dc=(spec, T._dc_timezone(tid)))


def test_c2_additions_clip_a_drop_and_keep_a_flat_step(monkeypatch):
    """Stock kW [2000, 5000, 5000, 3000] → MW [2, 3, 0, 0]: a stock-for-additions
    mutant reads [2, 5, 5, 3] and a no-clip mutant [2, 3, 0, -2]."""
    n, solve = _dc("eh_datacenter_staged")  # first COD 2027: nothing before it
    keys = [2027, 2030, 2035, 2040]
    monkeypatch.setattr(L, "_periods", lambda _n: keys)
    monkeypatch.setattr(
        L,
        "_it_periods",
        lambda _n, _s: pd.DataFrame(
            {"contracted_it_kw": [2000.0, 5000.0, 5000.0, 3000.0]}, index=keys
        ),
    )
    assert L._read_it_mw_added(n, solve, "", "MW", {}) == {
        2027: 2.0,
        2030: 3.0,
        2035: 0.0,
        2040: 0.0,
    }
    got = L._read_gpus_added(n, solve, "", "unit", {"kw_per_gpu": 2.0})
    assert got == {2027: 1000.0, 2030: 1500.0, 2035: 0.0, 2040: 0.0}


def test_c1_the_first_period_adds_on_the_brownfield_base():
    """0.5 MW in service before 2027: the base is neither 0 nor the first addition."""
    n, solve = _dc(
        "eh_datacenter_staged",
        [
            ((2020, 1, 1), 0.5),
            ((2027, 1, 1), 2.0),
            ((2030, 1, 1), 5.0),
            ((2035, 1, 1), 3.0),
        ],
    )
    assert L._it_base_kw(n, solve) == pytest.approx(500.0)
    got = _value(L.read(n, solve, "it_mw_added", "MW"))
    assert got == pytest.approx({2027: 1.5, 2030: 3.0, 2035: 0.0})


def test_c1_a_phase_from_the_first_periods_year_is_an_addition():
    """The flat DC hub: its one phase starts on 1 January of the snapshots' year, so
    it is added, never read as already there."""
    n, solve = _dc("eh_datacenter", [((2030, 1, 1), 36.0)])
    assert L._it_base_kw(n, solve) == 0.0
    assert _value(L.read(n, solve, "it_mw_added", "MW")) == pytest.approx({None: 36.0})
    n, solve = _dc("eh_datacenter", [((2029, 12, 31), 10.0), ((2030, 1, 1), 36.0)])
    assert _value(L.read(n, solve, "it_mw_added", "MW")) == pytest.approx({None: 26.0})


def test_c3_gpus_are_fractional_on_a_non_integer_kw_per_gpu():
    n, solve = _dc("eh_datacenter", [((2030, 1, 1), 36.0)])
    got = _value(L.read(n, solve, "gpus_added", "unit", kw_per_gpu=1.275))
    # 36000 / 1.275 = 28235.294...: fractional, never rounded up to 28236.
    assert got == pytest.approx({None: 28235.294117647060})
    assert got[None] != math.ceil(got[None])


@pytest.mark.parametrize(
    ("kw", "reason"),
    [
        (None, "kw_per_gpu_missing"),
        (0.0, "kw_per_gpu_zero"),
        (-1.0, "kw_per_gpu_negative"),
        (math.nan, "kw_per_gpu_not_finite"),
        (math.inf, "kw_per_gpu_not_finite"),
        (-math.inf, "kw_per_gpu_not_finite"),
    ],
)
def test_c3_an_unusable_kw_per_gpu_refuses_with_its_own_reason(kw, reason):
    n, solve = _dc("eh_datacenter", [((2030, 1, 1), 36.0)])
    got = L.read(n, solve, "gpus_added", "unit", kw_per_gpu=kw)
    assert got == L.NotEvaluated("gpus_added", reason)


def test_c3_the_mw_reader_takes_no_kw_per_gpu():
    n, solve = _dc("eh_datacenter", [((2030, 1, 1), 36.0)])
    a = L.read(n, solve, "it_mw_added", "MW", kw_per_gpu=None)
    b = L.read(n, solve, "it_mw_added", "MW", kw_per_gpu=2.0)
    assert a == b and a.params == ()
    g = L.read(n, solve, "gpus_added", "unit", kw_per_gpu=2.0)
    assert g.params == (("kw_per_gpu", 2.0),)


def test_c5_each_reader_reads_its_own_unit_only():
    n, solve = _dc("eh_datacenter", [((2030, 1, 1), 36.0)])
    specs = {s.id: s.units for s in L.catalogue(n, solve)}
    assert specs["it_mw_added"] == ("MW",)
    assert specs["gpus_added"] == ("unit",)
    for oid, unit in (
        ("it_mw_added", "kW_year"),
        ("it_mw_added", "MW_year"),
        ("it_mw_added", "unit"),
        ("gpus_added", "MW"),
    ):
        with pytest.raises(B.UnitNotAllowed):
            L.read(n, solve, oid, unit, kw_per_gpu=1.0)
    # A Facility line in kW is refused, never read as MW silently; MW is capex only.
    assert "kW_year" not in B.allowed_units("capex", "linked", specs["it_mw_added"])
    assert B.allowed_units("capex", "linked", specs["it_mw_added"]) == ("MW",)
    assert B.allowed_units("opex", "linked", specs["it_mw_added"]) == ()


def test_the_additions_are_offered_on_a_dc_solve_only():
    n, solve = _dc("eh_datacenter")
    ids = [s.id for s in L.catalogue(n, solve)]
    assert ids[-4:] == ["it_energy", "contracted_it_kw", "it_mw_added", "gpus_added"]
    no_dc = [s.id for s in L.catalogue(n, _solve(n))]
    assert "it_mw_added" not in no_dc and "gpus_added" not in no_dc
    assert L.ADDITION_KINDS == ("it_mw_added", "gpus_added")
    assert L.ledger_clash("it_mw_added", {"energy_import"}) is None
    assert L.ledger_clash("gpus_added", {"energy_import"}) is None


# ── where each addition lands (C4) ───────────────────────────────────────────

P = 1000.0  # price per MW


def _fac(**kw) -> B.LineItem:
    return _capex(
        name="Facility",
        category="facility",
        unit="MW",
        quantity=None,
        quantity_source="linked:it_mw_added@1",
        price=P,
        **kw,
    )


def _assets(bc) -> dict:
    return {
        a.name: a.overnight_cost for a in bc.case.assets if a.component == bcm.SOURCE
    }


def test_c4_single_period_books_its_addition_once():
    s = L.Series("it_mw_added", "MW", {None: 36.0}, {})
    bc = bcm.build_business_case(_ic(), _inputs(_fac()), {"Facility": s})
    assert _assets(bc) == {"Facility": 36000.0}
    assert "Facility" not in bc.case.asset_cod  # the case COD, as a typed line


def test_c4_multi_period_books_each_addition_where_it_lands():
    s = L.Series(
        "it_mw_added",
        "MW",
        {2031: 2.0, 2033: 3.0, 2035: 0.0, 2037: 4.0},
        {2031: 2.0, 2033: 2.0, 2035: 2.0, 2037: 2.0},
    )
    # The case runs 2031–2035: 2035 adds nothing, so it buys nothing, and 2037 lies
    # past the line's span.
    bc = bcm.build_business_case(_ic(), _inputs(_fac()), {"Facility": s})
    assert _assets(bc) == {"Facility": 2000.0, "Facility (2033)": 3000.0}
    assert bc.case.asset_cod["Facility (2033)"].year == 2033
    assert bc.case.asset_cod.get("Facility", bc.case.cod).year == 2031
    assert bc.case.inputs.depreciation_class_by_asset["Facility (2033)"] == "slm_10"


@pytest.mark.parametrize(
    ("added", "booked"),
    [
        # Every landing past the span: the line still reads, as not available.
        ({2037: 4.0}, {"Facility": None}),
        # A first period that adds nothing keeps the line's own name at zero.
        ({2031: 0.0, 2033: 3.0}, {"Facility": 0.0, "Facility (2033)": 3000.0}),
        # A landing in the span's last year books.
        ({2031: 2.0, 2035: 3.0}, {"Facility": 2000.0, "Facility (2035)": 3000.0}),
    ],
)
def test_c4_landings_at_the_edges_of_the_span(added, booked):
    s = L.Series("it_mw_added", "MW", added, {p: 2.0 for p in added})
    bc = bcm.build_business_case(_ic(), _inputs(_fac()), {"Facility": s})
    assert _assets(bc) == booked


def test_c4_a_period_running_at_the_lines_start_lands_in_its_first_year():
    s = L.Series("it_mw_added", "MW", {2031: 2.0, 2034: 3.0}, {2031: 3.0, 2034: 3.0})
    bc = bcm.build_business_case(_ic(), _inputs(_fac(start_year=2032)), {"Facility": s})
    assert _assets(bc) == {"Facility": 2000.0, "Facility (2034)": 3000.0}
    assert bc.case.asset_cod["Facility"].year == 2032
    # A period over before the line starts books nothing.
    s = L.Series("it_mw_added", "MW", {2031: 2.0, 2034: 3.0}, {2031: 1.0, 2034: 3.0})
    bc = bcm.build_business_case(_ic(), _inputs(_fac(start_year=2032)), {"Facility": s})
    assert _assets(bc) == {"Facility": 3000.0}
    assert bc.case.asset_cod["Facility"].year == 2034


def test_c4_each_landing_refreshes_on_its_own_years():
    s = L.Series("it_mw_added", "MW", {2031: 2.0, 2033: 3.0}, {2031: 2.0, 2033: 3.0})
    bc = bcm.build_business_case(
        _ic(), _inputs(_fac(refresh_years=2.0)), {"Facility": s}
    )
    rep = [r for r in bc.case.inputs.replacement_capex if r[1].startswith("Facility")]
    assert rep == [
        (2033, "Facility", 2000.0),
        (2035, "Facility", 2000.0),
        (2035, "Facility (2033)", 3000.0),
    ]


def test_c4_the_share_lines_read_the_total_of_every_landing():
    s = L.Series("it_mw_added", "MW", {2031: 2.0, 2033: 3.0}, {2031: 2.0, 2033: 3.0})
    ins = _line(
        name="Insurance",
        kind="opex",
        category="insurance",
        unit="share",
        quantity=0.01,
        price=None,
        quantity_source="share_of:capex",
    )
    bc = bcm.build_business_case(_ic(), _inputs(_fac(), ins), {"Facility": s})
    amounts = [
        ln.amount for t in bc.case.templates for ln in t.lines if ln.key == "Insurance"
    ]
    assert amounts and all(a == pytest.approx(-50.0) for a in amounts)


def test_c4_a_withheld_addition_reads_not_available():
    out = L.NotEvaluated("it_mw_added", "not_own_solve")
    bc = bcm.build_business_case(_ic(), _inputs(_fac()), {"Facility": out})
    assert _assets(bc) == {"Facility": None}


def test_c4_a_later_landings_name_never_meets_another_line():
    s = L.Series("it_mw_added", "MW", {2031: 2.0, 2033: 3.0}, {2031: 2.0, 2033: 3.0})
    other = _capex(name="Facility (2033)")
    with pytest.raises(B.NameDuplicate) as e:
        bcm.build_business_case(_ic(), _inputs(_fac(), other), {"Facility": s})
    assert e.value.field == "lines[0].name"


def test_c4_a_line_on_another_output_still_books_once():
    """Append-only (C6): a capex line on capacity in service keeps its one booking."""
    ln = _capex(
        name="cap",
        unit="MW_year",
        quantity=None,
        quantity_source="linked:capacity.Generator.pv@1",
    )
    s = L.Series(
        "capacity.Generator.pv",
        "MW_year",
        {2031: 2.0, 2033: 3.0},
        {2031: 2.0, 2033: 3.0},
    )
    bc = bcm.build_business_case(_ic(), _inputs(ln), {"cap": s})
    assert _assets(bc) == {"cap": 1200.0}


def test_c4_single_period_runs_to_a_finite_npv():
    s = L.Series("it_mw_added", "MW", {None: 36.0}, {})
    bc = bcm.build_business_case(_ic(), _inputs(_fac()), {"Facility": s})
    npv = run_case(bc.case, PACK).metrics["project_post_tax_npv"]
    assert npv is not None and math.isfinite(npv)


# ── digests (C6) ─────────────────────────────────────────────────────────────

# Computed on master (1d2b790d) in a fresh worktree, by this file's own fixtures.
_HASH_LINKED = "44e72846f4412bcf7464c035e7f201bd"
_HASH_STAGED = "851844c1b4b8dacb5c24bfb12ed9551c"
_NPV_STAGED = (
    -244852.76169279276
)  # -244885.775 before E5-24 (2000 paid a year early: / 1.02)


def _staged():
    staff = _line(
        name="Staff",
        kind="opex",
        category="staff",
        unit="kW_month",
        quantity=None,
        price=3.0,
        quantity_source="linked:contracted_it_kw@1",
    )
    k = L.Series(
        "contracted_it_kw",
        "kW_month",
        {2031: 24000.0, 2036: 60000.0},
        {2031: 5.0, 2036: 5.0},
    )
    inputs = _inputs(
        staff, _capex(), _capex(name="stage2", start_year=2034, refresh_years=3.0)
    )
    return inputs, {"Staff": k}


def test_c6_a_case_without_the_new_readers_keeps_its_digest_and_outcome():
    ic = _ic()
    linked = _line(
        name="nh3", quantity=None, quantity_source="linked:served_product.nh3@1"
    )
    s = L.Series("served_product.nh3", "t", {None: 100.0}, {})
    a = _inputs(_line(), linked, preset="eh_site@1", receivable_days=30.0)
    assert bcm.business_case_hash(ic, a, {"nh3": s}) == _HASH_LINKED
    inputs, outputs = _staged()
    bc = bcm.build_business_case(ic, inputs, outputs)
    assert bc.hash == _HASH_STAGED
    assert run_case(bc.case, PACK).metrics["project_post_tax_npv"] == _NPV_STAGED


def test_c6_kw_per_gpu_enters_the_digest_of_a_gpu_line_only():
    ln = _capex(
        name="IT hardware",
        category="it_hardware",
        unit="unit",
        quantity=None,
        quantity_source="linked:gpus_added@1",
    )

    def h(params):
        s = L.Series("gpus_added", "unit", {None: 0.0}, {}, params=params)
        return bcm.business_case_hash(_ic(), _inputs(ln), {"IT hardware": s})

    assert h((("kw_per_gpu", 1.0),)) != h((("kw_per_gpu", 2.0),))
    assert bcm._bound(L.Series("x", "MW", {None: 1.0}, {})).keys() == {
        "id",
        "unit",
        "derived",
        "per_period",
        "years",
    }
