# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Business-case 05: the engine, the P&L and the KPIs (spec §3, §7; GK B BC1–BC8,
G-C1..G-C8 and the 05 plan conditions C1–C9, issue 05 ## Comments).

The IC case is `eh_site`-shaped: a PV and a battery behind the site's grid connection,
the bill, the export and the assets' fixed O&M, with the site-today bill as the
counterfactual. The business-case lines are typed (and two linked) on top of it."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import subprocess
import sys
from datetime import date

import numpy as np
import pytest

from models.business_case import (
    CATEGORY_STREAM,
    BusinessCaseInputs,
    CapexMissing,
    CapexNotOwned,
    DoubleCount,
    FacilityCapexMissing,
    ItCapexMissing,
    LineItem,
    LinkedOutputMissing,
    NameDuplicate,
    OutsideHorizon,
    PresetRule,
    PriceNotEstablished,
    ShareCycle,
    VolumeFactorUnclassified,
    VolumeFactorTypedLine,
)
from models.finance import DebtTranche, FinanceInputs, Incentive
from services.business_case.linked_outputs import NotEvaluated, Series
from services.finance import business_case as bcm
from services.finance.business_case import (
    BREAK_EVEN_TOL,
    break_even,
    build_business_case,
    business_case_hash,
    cash_bridge,
    kpis,
    pnl,
)
from services.finance.case import (
    CONTRACT_CLASS,
    AssetFinance,
    FinanceCase,
    AssetPart,
    FinanceRefused,
    LpBasis,
    Template,
    TemplateLine,
)
from services.finance.cashflow import STREAM_CLASS
from services.finance.engine import _net, run_case
from services.finance.packs.base import load_pack
from services.finance.report import ENERGY_BILL_STREAMS, _fallback_hash

PACK = load_pack("us_federal", as_of=date(2030, 1, 1))
ESC = {"opex": 0.02, "tariff": 0.03, "export": 0.01, "capex": 0.02, "ppa": 0.0}


def _fin(**over) -> FinanceInputs:
    kw = dict(
        currency="USD",
        financial_close=date(2030, 1, 1),
        capex_phasing=[1.0],
        contingency_share=0.0,
        analysis_years=5,
        escalation=dict(ESC),
        degradation_by_asset={"pv": 0.0},
        tax_losses="offset_other_income",
        financing_fee_tax="not_deducted",
        wacc_nominal=0.07,
        cost_of_equity=0.09,
        inflation=0.02,
        state_rate=0.0,
        acquisition_date=date(2030, 6, 1),
        small_business_163j=True,
        depreciation_class_by_asset={"pv": "slm_20", "battery": "slm_10"},
    )
    kw.update(over)
    return FinanceInputs(**kw)


def _ic(*, lines=None, **fin_over) -> FinanceCase:
    lines = (
        lines
        if lines is not None
        else (
            TemplateLine("bill", "energy_import", -300.0, "tariff"),
            TemplateLine("export", "energy_export", 120.0, "export"),
            TemplateLine("fom", "fom", -20.0, "opex"),
        )
    )
    return FinanceCase(
        inputs=_fin(**fin_over),
        owner="o",
        base_year=2031,
        cod=date(2031, 1, 1),
        templates=(Template(2031, tuple(lines), energy_mwh={"pv": 10.0}),),
        counterfactual=(
            Template(2031, (TemplateLine("bill", "energy_import", -500.0, "tariff"),)),
        ),
        counterfactual_hash="cf0123456789abcd",
        assets=(
            AssetFinance("pv", "Generator", 1000.0, 25.0, carrier="solar"),
            AssetFinance("battery", "StorageUnit", 400.0, 15.0, carrier="battery"),
        ),
    )


def _line(**kw) -> LineItem:
    base = dict(
        name="product",
        kind="revenue",
        category="product_sale",
        unit="t",
        quantity=10.0,
        price=50.0,
        escalation="opex",
    )
    base.update(kw)
    return LineItem(**base)


def _capex(**kw) -> LineItem:
    base = dict(
        name="plant",
        kind="capex",
        category="equipment",
        unit="lump",
        quantity=1.0,
        price=600.0,
        escalation="capex",
        life_years=10.0,
    )
    base.update(kw)
    return LineItem(**base)


def _inputs(*lines, **kw) -> BusinessCaseInputs:
    return BusinessCaseInputs(lines=list(lines), **kw)


def _run(inputs, ic=None, outputs=None):
    bc = build_business_case(ic or _ic(), inputs, outputs or {})
    return bc, run_case(bc.case, PACK)


def _years(r):
    return [int(y) for y in r.tl.years]


def _at(r, year):
    return _years(r).index(year)


# ── STREAM_CLASS (G-C1, C8) ─────────────────────────────────────────────────

# The rows before slice 05, frozen (C8): slice 05 adds rows, never changes one.
_FROZEN_STREAM_CLASS = {
    "energy_import": "tariff",
    "network_capacity": "tariff",
    "network_energy": "tariff",
    "demand_charge": "tariff",
    "retail_fixed": "tariff",
    "certificates": "tariff",
    "tax": "tariff",
    "energy_export": "export",
    "ancillary": "export",
    "energy_wholesale": "export",
    "ppa_settlement": CONTRACT_CLASS,
    "cfd_settlement": CONTRACT_CLASS,
    "lease": CONTRACT_CLASS,
    "eaas_fee": CONTRACT_CLASS,
    "dr_availability": CONTRACT_CLASS,
    "dr_activation": CONTRACT_CLASS,
    "fom": "opex",
    "vom": "opex",
    "other": "opex",
    "fuel": "fuel",
    "lost_production": "fuel",
    "capex": "capex",
}
_FROZEN_BILL_STREAMS = (
    "certificates",
    "demand_charge",
    "energy_import",
    "network_capacity",
    "network_energy",
    "retail_fixed",
    "tax",
)


def test_every_category_has_its_stream_class_row():
    for (kind, category), (stream, cls) in CATEGORY_STREAM.items():
        if kind == "capex":
            assert stream is None, category
            continue
        assert STREAM_CLASS[stream] == cls, (kind, category)


def test_the_pre_existing_stream_rows_and_bill_streams_are_unchanged():
    assert {k: STREAM_CLASS[k] for k in _FROZEN_STREAM_CLASS} == _FROZEN_STREAM_CLASS
    new = set(STREAM_CLASS) - set(_FROZEN_STREAM_CLASS)
    assert new == {s for s, _ in CATEGORY_STREAM.values() if s is not None}
    assert ENERGY_BILL_STREAMS == _FROZEN_BILL_STREAMS
    assert not any(STREAM_CLASS[s] == "tariff" for s in new)


def test_an_empty_business_case_is_the_ic_on_its_own_line_for_line():
    """Per-year templates change nothing: no BC lines = the IC without counterfactual."""
    ic = _ic()
    _, r = _run(_inputs(), ic)
    ref = run_case(
        dataclasses.replace(ic, counterfactual=(), counterfactual_hash=None), PACK
    )
    assert set(r.op.lines) == set(ref.op.lines)
    assert {m.stream for m in r.op.line_meta.values()} == {
        m.stream for m in ref.op.line_meta.values()
    }
    for k in ref.op.lines:
        np.testing.assert_array_equal(r.op.lines[k], ref.op.lines[k])
    for k, v in ref.cash.items():
        np.testing.assert_array_equal(r.cash[k], v)
    assert r.metrics == ref.metrics


# ── BC1, C1, C9: the IC is untouched; the BC hash is its own domain ──────────


def test_bc1_the_build_leaves_the_ic_case_and_its_dicts_untouched():
    ic = _ic()
    dep, rep, cod = (
        ic.inputs.depreciation_class_by_asset,
        ic.inputs.replacement_capex,
        ic.asset_cod,
    )
    snap = (dict(dep), list(rep), dict(cod))
    before = run_case(ic, PACK)
    inputs = _inputs(
        _line(),
        _capex(refresh_years=2.0),
        _capex(name="later", start_year=2033),
    )
    bc = build_business_case(ic, inputs, {})
    assert ic.inputs.depreciation_class_by_asset is dep
    assert ic.inputs.replacement_capex is rep
    assert ic.asset_cod is cod
    assert (dict(dep), list(rep), dict(cod)) == snap
    assert bc.case.inputs.depreciation_class_by_asset is not dep
    assert bc.case.inputs.replacement_capex is not rep
    assert bc.case.asset_cod is not cod
    after = run_case(ic, PACK)
    assert after.metrics == before.metrics
    for k, v in before.cash.items():
        np.testing.assert_array_equal(after.cash[k], v)


def test_bc1_the_bc_hash_is_its_own_domain_and_covers_each_input():
    ic = _ic()
    linked = _line(
        name="nh3", quantity=None, quantity_source="linked:served_product.nh3@1"
    )
    s = Series("served_product.nh3", "t", {None: 100.0}, {})
    base = _inputs(_line(), linked, preset="eh_site@1", receivable_days=30.0)
    h = business_case_hash(ic, base, {"nh3": s})
    assert h != _fallback_hash(ic)
    assert h == business_case_hash(ic, base.model_copy(deep=True), {"nh3": s})
    assert h == build_business_case(ic, base, {"nh3": s}).hash
    # Nothing else: an output no line links to does not enter the hash.
    assert h == business_case_hash(ic, base, {"nh3": s, "unused": s})
    changed = [
        business_case_hash(
            ic, base.model_copy(update={"preset": "eh_site@2"}), {"nh3": s}
        ),
        business_case_hash(
            ic, base.model_copy(update={"receivable_days": 45.0}), {"nh3": s}
        ),
        business_case_hash(
            ic,
            _inputs(
                _line(price=51.0), linked, preset="eh_site@1", receivable_days=30.0
            ),
            {"nh3": s},
        ),
        business_case_hash(
            ic, base, {"nh3": Series("served_product.nh3", "t", {None: 99.0}, {})}
        ),
        business_case_hash(
            ic, base, {"nh3": NotEvaluated("served_product.nh3", "stale")}
        ),
    ]
    assert h not in changed and len(set(changed)) == len(changed)


_DIGESTS = """
import json, sys
from datetime import date
from models.finance import FinanceInputs
from services.finance.case import FinanceCase
from services.finance.investment_case_runner import json_digest
from services.finance.report import _fallback_hash
assert "services.finance.business_case" not in sys.modules
fin = FinanceInputs.model_validate_json(sys.stdin.read())
case = FinanceCase(inputs=fin, owner="o", base_year=2031, cod=date(2031, 1, 1),
                   templates=(), assets=())
print(json.dumps([_fallback_hash(case), json_digest(fin.model_dump(mode="json"))]))
assert "services.finance.business_case" not in sys.modules
"""


def test_c9_the_ic_digests_are_unchanged_by_the_bc_import_and_a_build():
    from services.finance.investment_case_runner import json_digest

    ic = _ic()

    def digests():
        return [_fallback_hash(ic), json_digest(ic.inputs.model_dump(mode="json"))]

    raw = ic.inputs.model_dump_json()
    before = digests()
    build_business_case(
        ic,
        _inputs(
            _line(), _capex(refresh_years=2.0), _capex(name="later", start_year=2033)
        ),
        {},
    )
    # The build changes no IC digest (taken before and after it, #1404 item 5) ...
    assert digests() == before
    here = before
    # ... and the BC import changes none: a process that never imports it agrees.
    out = subprocess.run(
        [sys.executable, "-c", _DIGESTS],
        input=raw,
        capture_output=True,
        text=True,
        check=True,
        cwd=str(__import__("pathlib").Path(__file__).resolve().parents[1]),
    )
    assert json.loads(out.stdout) == here


def test_b2_the_bc_has_no_counterfactual_and_the_ic_no_bc_line():
    ic = _ic()
    bc = build_business_case(ic, _inputs(_line()), {})
    assert bc.case.counterfactual == () and bc.case.counterfactual_hash is None
    assert not any(ln.source == "business_case" for t in ic.templates for ln in t.lines)
    bc_lines = {
        ln.key
        for t in bc.case.templates
        for ln in t.lines
        if ln.source == "business_case"
    }
    assert bc_lines == {"product"}


# ── G1 compile ──────────────────────────────────────────────────────────────


def test_a_revenue_line_is_its_category_stream_signed_and_escalated():
    _, r = _run(
        _inputs(
            _line(),
            _line(
                name="staff",
                kind="opex",
                category="staff",
                unit="unit",
                quantity=2.0,
                price=30.0,
            ),
        )
    )
    assert r.op.line_meta["product"].stream == "product_revenue"
    assert r.op.line_meta["staff"].stream == "bc_staff"
    for y in range(2031, 2036):
        i = _at(r, y)
        assert r.op.lines["product"][i] == pytest.approx(500.0 * 1.02 ** (y - 2031))
        assert r.op.lines["staff"][i] == pytest.approx(-60.0 * 1.02 ** (y - 2031))
    assert r.op.lines["product"][_at(r, 2030)] == 0.0


def test_a_line_with_a_non_base_money_year_escalates_from_it():
    _, r = _run(_inputs(_line(money_year=2028)))
    for y in range(2031, 2036):
        assert r.op.lines["product"][_at(r, y)] == pytest.approx(
            500.0 * 1.02 ** (y - 2028)
        )


def test_a_contract_line_uses_its_indexation_and_a_grid_cell_does_not_escalate():
    ln = _line(
        escalation="contract",
        indexation=0.05,
        price_by_year={2033: 70.0},
        quantity_by_year={2034: 4.0},
        start_year=2032,
        end_year=2034,
    )
    _, r = _run(_inputs(ln))
    v = r.op.lines["product"]
    assert v[_at(r, 2031)] == 0.0 and v[_at(r, 2035)] == 0.0
    assert v[_at(r, 2032)] == pytest.approx(500.0 * 1.05)
    assert v[_at(r, 2033)] == pytest.approx(700.0)  # the cell, unescalated
    assert v[_at(r, 2034)] == pytest.approx(4.0 * 50.0 * 1.05**3)


def test_kw_month_and_kw_year_are_real_units():
    a = _line(
        name="a", category="lease", unit="kW_month", quantity=100.0 * 12, price=2.0
    )
    b = _line(name="b", category="lease", unit="kW_year", quantity=100.0, price=24.0)
    _, r = _run(_inputs(a, b))
    np.testing.assert_allclose(r.op.lines["a"], r.op.lines["b"])


def test_bc6_a_linked_line_reads_served_only_and_unserved_earns_nothing():
    ln = _line(
        name="nh3",
        quantity=None,
        quantity_source="linked:served_product.nh3@1",
        price=400.0,
    )
    full = Series("served_product.nh3", "t", {None: 100.0}, {})
    short = Series("served_product.nh3", "t", {None: 90.0}, {})
    _, r_full = _run(_inputs(ln), outputs={"nh3": full})
    bc, r_short = _run(_inputs(ln), outputs={"nh3": short})
    for y in range(2031, 2036):
        i = _at(r_full, y)
        assert r_full.op.lines["nh3"][i] - r_short.op.lines["nh3"][i] == pytest.approx(
            10.0 * 400.0 * 1.02 ** (y - 2031)
        )
    blob = json.dumps(
        [dataclasses.asdict(t) for t in bc.case.templates]
        + [
            bc.case.inputs.model_dump(mode="json"),
            r_short.flags,
            list(pnl(r_short).rows),
        ],
        default=str,
    ).lower()
    assert "voll" not in blob and "lost_load" not in blob


def test_a_not_evaluated_or_uncovered_linked_quantity_is_never_zero():
    ln = _line(name="nh3", quantity=None, quantity_source="linked:served_product.nh3@1")
    _, r = _run(
        _inputs(ln), outputs={"nh3": NotEvaluated("served_product.nh3", "stale")}
    )
    assert r.op.revenue is None
    assert "line_not_established:nh3" in r.op.reasons["operating"]
    # A multi-period series that covers only 2031–2032: later years are not established.
    part = Series("served_product.nh3", "t", {2031: 100.0}, {2031: 2.0})
    _, r = _run(_inputs(ln), outputs={"nh3": part})
    assert "line_not_established:nh3" in r.op.reasons["operating"]


# ── capex (G1, Q1–Q3) ────────────────────────────────────────────────────────


def test_a_capex_line_is_an_owner_asset_on_its_own_depreciation_class():
    bc, r = _run(
        _inputs(
            _capex(),
            _capex(
                name="kit", depreciation="declining_balance", rate=0.25, life_years=8.0
            ),
        )
    )
    a = {x.name: x for x in bc.case.assets}
    assert (
        a["plant"].overnight_cost == 600.0 and a["plant"].component == "business_case"
    )
    assert math.isinf(a["plant"].lifetime_years)
    cls = bc.case.inputs.depreciation_class_by_asset
    assert cls["plant"] == "slm_10" and cls["kit"] == "db_0.25_8"
    assert cls["pv"] == "slm_20"
    assert r.sections["tax"] == "ok"
    assert float(r.op.capex.sum()) == pytest.approx(
        (1000 + 400 + 600 + 600) / 1.02
    )  # paid a year before the case's year (E5-24)


@pytest.mark.parametrize("money_year", [2028, 2034])
def test_q1_capex_in_another_money_year_converts_at_the_capex_rate(money_year):
    bc = build_business_case(_ic(), _inputs(_capex(money_year=money_year)), {})
    plant = next(a for a in bc.case.assets if a.name == "plant")
    assert plant.overnight_cost == pytest.approx(600.0 * 1.02 ** (2031 - money_year))


def test_q1_a_missing_capex_rate_is_not_established_never_zero_percent():
    esc = {k: v for k, v in ESC.items() if k != "capex"}
    bc, r = _run(_inputs(_capex(money_year=2028)), _ic(escalation=esc))
    assert next(a for a in bc.case.assets if a.name == "plant").overnight_cost is None
    assert "overnight_cost_missing:plant" in r.op.reasons["capex"]


def test_q2_capex_after_cod_is_a_stage_and_past_the_horizon_is_refused():
    bc, r = _run(_inputs(_capex(start_year=2033)))
    assert bc.case.asset_cod["plant"].year == 2033
    assert [s[0] for s in r.op.stage_items] == ["plant"]
    with pytest.raises(OutsideHorizon) as e:
        build_business_case(_ic(), _inputs(_capex(start_year=2040)), {})
    assert e.value.field == "lines[0].start_year"


def test_q2_the_staged_incentive_refusal_fires_through_the_bc_path():
    grant = Incentive(kind="grant", amount=100.0, grant_tax_treatment="taxable")
    bc = build_business_case(
        _ic(incentives=[grant]), _inputs(_capex(start_year=2033)), {}
    )
    with pytest.raises(FinanceRefused) as e:
        run_case(bc.case, PACK)
    assert e.value.code == "staged_incentive_not_supported:plant"


def test_refresh_capex_lands_in_start_plus_k_refresh_up_to_end_inclusive():
    bc, r = _run(_inputs(_capex(refresh_years=2.0)))
    assert sorted(bc.case.inputs.replacement_capex) == [
        (2033, "plant", 600.0),
        (2035, "plant", 600.0),
    ]
    rep = r.op.replacement
    hit = [y for y in _years(r) if rep[_at(r, y)] != 0.0]
    assert hit == [2033, 2035]
    assert rep[_at(r, 2033)] == pytest.approx(600.0 * 1.02**2)
    _, r0 = _run(_inputs(_capex()))
    dep, dep0 = r.tax.depreciation["federal"], r0.tax.depreciation["federal"]
    assert dep[_at(r, 2033)] > dep0[_at(r, 2033)]  # the vintage depreciates
    bc, _ = _run(_inputs(_capex(refresh_years=2.0, end_year=2034)))
    assert [y for y, *_ in bc.case.inputs.replacement_capex] == [2033]


def test_q3_a_non_integral_life_leaves_tax_and_every_post_tax_kpi_not_established():
    ic, inputs = _ic(), _inputs(_line(price=200.0), _capex(life_years=7.5))
    bc, r = _run(inputs, ic)
    assert r.tax_unlevered is None
    assert any(
        x.startswith("tax_input_missing:depreciation_class:plant")
        for x in r.reasons["tax"]
    )
    k = kpis(r, pnl(r))
    for name in (
        "project_npv",
        "project_irr",
        "equity_npv",
        "equity_irr",
        "payback_years",
    ):
        assert k[name].value is None and k[name].status == "not_established", name
        assert "tax" in k[name].reason, name
    be = break_even(ic, inputs, {}, "product", PACK)
    assert be["status"] == "break_even_not_established" and be["price"] is None


# ── share_of (G6, C3) ───────────────────────────────────────────────────────


def test_a_share_of_revenue_reads_the_revenue_lines_nominal_value():
    share = _line(
        name="royalty",
        kind="opex",
        category="other",
        unit="share",
        quantity=0.1,
        price=None,
        quantity_source="share_of:revenue",
        escalation="opex",
    )
    other = _line(name="o2", category="by_product", price=10.0, escalation="export")
    _, r = _run(_inputs(_line(), other, share))
    rev = r.op.lines["product"] + r.op.lines["o2"]
    np.testing.assert_allclose(r.op.lines["royalty"], -0.1 * rev, rtol=1e-12)


def test_a_share_of_capex_is_base_money_escalated_by_the_lines_class():
    share = _line(
        name="upkeep",
        kind="opex",
        category="maintenance",
        unit="share",
        quantity=0.02,
        price=None,
        quantity_source="share_of:capex",
        escalation="tariff",
    )
    _, r = _run(_inputs(_capex(), _capex(name="kit", price=400.0), share))
    for y in range(2031, 2036):
        assert r.op.lines["upkeep"][_at(r, y)] == pytest.approx(
            -0.02 * 1000.0 * 1.03 ** (y - 2031)
        )


def test_c3_a_share_whose_base_holds_a_share_is_refused_at_build():
    a = _line(
        name="s1",
        kind="opex",
        category="other",
        unit="share",
        quantity=0.1,
        price=None,
        quantity_source="share_of:opex",
    )
    with pytest.raises(ShareCycle) as e:
        build_business_case(
            _ic(),
            _inputs(_line(name="staff", kind="opex", category="staff", unit="unit"), a),
            {},
        )
    assert e.value.field == "lines[1].quantity_source"


# ── refusals at build (BC7, C2, C4) ─────────────────────────────────────────


def test_bc7_c2_c4_build_refuses_with_the_line_and_column():
    req = PresetRule(
        requires=["it_hardware", "facility", "equipment"], excludes=["other"]
    )
    cases = [
        (_inputs(_line(price=None)), PriceNotEstablished, "lines[0].price"),
        (
            _inputs(_line(preset_rule=req), _capex(category="other")),
            ItCapexMissing,
            "lines[0].preset_rule.requires[it_hardware]",
        ),
        (
            _inputs(_line(preset_rule=PresetRule(requires=["facility"]))),
            FacilityCapexMissing,
            "lines[0].preset_rule.requires[facility]",
        ),
        (
            _inputs(_line(preset_rule=PresetRule(requires=["equipment"]))),
            CapexMissing,
            "lines[0].preset_rule.requires[equipment]",
        ),
        (
            _inputs(_line(preset_rule=PresetRule(excludes=["equipment"])), _capex()),
            CapexNotOwned,
            "lines[1].category",
        ),
        (_inputs(_line(name="bill")), NameDuplicate, "lines[0].name"),
        (_inputs(_line(), _capex(name="pv")), NameDuplicate, "lines[1].name"),
        (
            _inputs(
                _line(
                    name="nh3",
                    quantity=None,
                    quantity_source="linked:served_product.nh3@1",
                )
            ),
            LinkedOutputMissing,
            "served_product.nh3",
        ),
    ]
    for inputs, exc, field in cases:
        with pytest.raises(exc) as e:
            build_business_case(_ic(), inputs, {})
        assert e.value.field == field, (exc, e.value.field)


def test_c4_a_linked_quantity_the_ic_ledger_prices_is_refused_double_count():
    ln = _line(
        name="exp",
        category="other",
        unit="MWh",
        quantity=None,
        quantity_source="linked:export.poc_grid@1",
    )
    s = Series("export.poc_grid", "MWh", {None: 10.0}, {})
    with pytest.raises(DoubleCount) as e:
        build_business_case(_ic(), _inputs(ln), {"exp": s})
    assert (
        e.value.field == "lines[0].quantity_source"
        and e.value.stream == "energy_export"
    )


# ── the P&L (BC3, BC4, BC5, C6) ─────────────────────────────────────────────


def test_bc4_the_pnl_is_op_by_stream_and_ebitda_ties_to_net_total():
    _, r = _run(
        _inputs(
            _line(price=200.0),
            _line(
                name="staff",
                kind="opex",
                category="staff",
                unit="unit",
                quantity=1.0,
                price=100.0,
            ),
        )
    )
    p = pnl(r)
    net = _net(r.op)
    np.testing.assert_array_equal(p.rows["ebitda"], net)
    np.testing.assert_array_equal(p.rows["revenue"], r.op.revenue)
    assert set(p.streams) == {m.stream for m in r.op.line_meta.values()}
    np.testing.assert_allclose(np.sum(list(p.streams.values()), axis=0), net, atol=1e-6)
    i = _at(r, 2032)
    # A year with net > 0 where gross ≠ net: op_incremental's clipped revenue is not it.
    assert net[i] > 0 and p.rows["revenue"][i] != pytest.approx(net[i])
    assert p.rows["revenue"][i] != pytest.approx(
        np.clip(r.op_incremental["net"], 0, None)[i]
    )


def test_c6_the_ebitda_tie_is_exact_on_order_sensitive_values():
    ic = _ic(lines=(TemplateLine("fom", "fom", -1.0, "opex"),))
    _, r = _run(
        _inputs(
            _line(name="big", unit="unit", quantity=1.0, price=1e16),
            _line(name="one", unit="unit", quantity=1.0, price=1.0),
            _line(
                name="c1",
                kind="opex",
                category="staff",
                unit="unit",
                quantity=1.0,
                price=1.0,
            ),
        ),
        ic,
    )
    np.testing.assert_array_equal(pnl(r).rows["ebitda"], _net(r.op))


def _tol(p, i):
    return 1e-6 * max(abs(float(p.rows["revenue"][i])), 1.0)


def test_bc5_the_tax_is_the_engines_and_the_cash_ties_each_year():
    loan = DebtTranche(
        kind="term_loan",
        amount=800.0,
        rate=0.05,
        tenor_years=4,
        upfront_fee=0.0,
        dsra_months=0,
        grace_years=0,
        commitment_fee=0.0,
    )
    _, r = _run(
        _inputs(_line(price=200.0), _capex(refresh_years=2.0)), _ic(debt=[loan])
    )
    p = pnl(r)
    np.testing.assert_array_equal(p.rows["tax"], r.tax_unlevered.total_liability)
    np.testing.assert_array_equal(p.rows["tax_equity"], r.tax.total_liability)
    for key in ("project_post_tax", "equity_post_tax"):
        for i in range(r.tl.n):
            assert abs(p.rows[key][i] - r.cash[key][i]) <= _tol(p, i), (key, i)
    # The mutant: a second tax computation (flat 21 % of EBIT) breaks the tie.
    rows = dict(p.rows)
    rows["tax"] = np.clip(0.21 * rows["ebit"], 0, None)
    bad = cash_bridge(rows)
    assert any(
        abs(bad["project_post_tax"][i] - r.cash["project_post_tax"][i]) > _tol(p, i)
        for i in range(r.tl.n)
    )


def test_bc3_working_capital_is_in_the_cash_bridge_only():
    inputs = _inputs(_line(price=200.0), _capex())
    _, r = _run(inputs)
    p0 = pnl(r)
    p30 = pnl(r, receivable_days=30.0)
    for row in (
        "revenue",
        "ebitda",
        "depreciation",
        "ebit",
        "tax",
        "net_income",
        "project_post_tax",
        "equity_post_tax",
    ):
        np.testing.assert_array_equal(p0.rows[row], p30.rows[row])
    assert p0.rows["working_capital_change"] is None
    wc = p30.rows["working_capital_change"]
    assert abs(wc.sum()) < 1e-9 and wc[_at(r, 2031)] < 0 and wc[-1] > 0
    for k in ("project", "equity"):
        np.testing.assert_allclose(
            p30.rows[f"{k}_after_working_capital"], p30.rows[f"{k}_post_tax"] + wc
        )


def test_a_hand_checked_three_year_case():
    """Revenue 100, staff 20, plant 200 straight-line over 2 years refreshed in 2033,
    no escalation, 21 % federal tax, no debt."""
    ic = _ic(
        lines=(TemplateLine("fom", "fom", 0.0, "opex"),),
        analysis_years=3,
        escalation={k: 0.0 for k in ESC},
    )
    ic = dataclasses.replace(
        ic, assets=(AssetFinance("pv", "Generator", 0.0, 25.0, carrier="solar"),)
    )
    inputs = _inputs(
        _line(unit="unit", quantity=1.0, price=100.0),
        _line(
            name="staff",
            kind="opex",
            category="staff",
            unit="unit",
            quantity=1.0,
            price=20.0,
        ),
        _capex(price=200.0, life_years=2.0, refresh_years=2.0),
    )
    _, r = _run(inputs, ic)
    p = pnl(r)
    ops = [_at(r, y) for y in (2031, 2032, 2033)]
    assert [p.rows["revenue"][i] for i in ops] == pytest.approx([100.0] * 3)
    assert [p.rows["ebitda"][i] for i in ops] == pytest.approx([80.0] * 3)
    # 200 over two years; the 2033 refresh (200) is written off in the last year.
    assert [p.rows["depreciation"][i] for i in ops] == pytest.approx(
        [100.0, 100.0, 200.0]
    )
    assert [p.rows["ebit"][i] for i in ops] == pytest.approx([-20.0, -20.0, -120.0])
    # Losses offset other income: tax is 21 % of EBIT, a credit when negative.
    assert [p.rows["tax"][i] for i in ops] == pytest.approx([-4.2, -4.2, -25.2])
    assert [p.rows["net_income"][i] for i in ops] == pytest.approx(
        [-15.8, -15.8, -94.8]
    )
    assert p.rows["capex"][_at(r, 2030)] == pytest.approx(200.0)
    assert p.rows["replacement"][_at(r, 2033)] == pytest.approx(200.0)


# ── KPIs (BC2, BC8, C5) ─────────────────────────────────────────────────────


def test_bc2_a_margin_zero_pass_through_nets_out():
    pt = _line(
        name="pt",
        category="cost_recovery",
        unit="unit",
        quantity=1.0,
        price=300.0,
        escalation="tariff",
    )
    cap = {"pv": 2.0, "battery": 1.0}
    _, ra = _run(_inputs(_line()))
    _, rb = _run(_inputs(_line(), pt))
    ka, kb = kpis(ra, pnl(ra), capacity=cap), kpis(rb, pnl(rb), capacity=cap)
    pb = pnl(rb)
    np.testing.assert_allclose(
        pb.rows["ebitda_net_of_pass_through"], pnl(ra).rows["ebitda"]
    )
    assert kb["ebitda_margin_net"].value == pytest.approx(
        ka["ebitda_margin_gross"].value
    )
    assert kb["revenue_per_capacity_net"].value == pytest.approx(
        ka["revenue_per_capacity_gross"].value
    )
    assert kb["ebitda_margin_gross"].value != pytest.approx(
        ka["ebitda_margin_gross"].value
    )
    assert kb["revenue_per_capacity_gross"].unit == "USD/MW-year"
    assert kb["revenue_per_capacity_gross"].basis == {
        "assets": ["battery", "pv"],
        "capacity": 3.0,
        "unit": "MW",
    }
    t = kpis(rb, pb, capacity={"nh3_loop": 2.0}, capacity_unit="t_per_year")
    assert t["revenue_per_capacity_gross"].unit == "USD/t_per_year-year"
    assert t["revenue_per_capacity_gross"].value == pytest.approx(
        kb["revenue_per_capacity_gross"].value * 3.0 / 2.0
    )


def test_c5_no_kpi_is_ever_non_finite():
    ic = _ic(lines=(TemplateLine("fom", "fom", -20.0, "opex"),))
    # No capex either, so every year's post-tax cash is ≤ 0.
    ic = dataclasses.replace(
        ic, assets=(AssetFinance("pv", "Generator", 0.0, 25.0, carrier="solar"),)
    )
    _, r = _run(_inputs(), ic)
    p = pnl(r)
    k = kpis(r, p, capacity={"pv": 0.0})
    assert (
        k["ebitda_margin_gross"].status == "n/a"
        and k["ebitda_margin_gross"].value is None
    )
    assert all(v is None for v in p.rows["ebitda_margin"])
    assert k["revenue_per_capacity_gross"].status == "not_established"
    assert kpis(r, p)["revenue_per_capacity_gross"].status == "not_established"
    assert (
        kpis(r, p, capacity={})["revenue_per_capacity_gross"].status
        == "not_established"
    )
    # All cash negative: no sign change, so the IRR is n/a.
    assert k["project_irr"].status == "n/a" and k["project_irr"].value is None
    for v in k.values():
        assert v.value is None or math.isfinite(v.value)


def test_bc8_dscr_is_na_without_debt_and_a_number_with_it():
    _, r = _run(_inputs(_line(price=200.0)))
    k = kpis(r, pnl(r))
    assert k["min_dscr"].status == "n/a" and k["min_dscr"].value is None
    loan = DebtTranche(
        kind="term_loan",
        amount=800.0,
        rate=0.05,
        tenor_years=4,
        upfront_fee=0.0,
        dsra_months=0,
        grace_years=0,
        commitment_fee=0.0,
    )
    _, r = _run(_inputs(_line(price=200.0)), _ic(debt=[loan]))
    k = kpis(r, pnl(r))
    assert k["min_dscr"].status == "ok" and math.isfinite(k["min_dscr"].value)


def test_bc8_c7_break_even_brackets_its_root_and_reruns_to_zero(monkeypatch):
    ic, inputs = (
        _ic(),
        _inputs(
            _line(price=50.0),
            _line(name="o2", category="by_product"),
            _line(
                name="fee",
                kind="opex",
                category="other",
                unit="share",
                quantity=0.05,
                price=None,
                quantity_source="share_of:revenue/by_product",
            ),
        ),
    )
    seen = []
    real = bcm.run_case

    def spy(case, *a, **kw):
        seen.append(case)
        return real(case, *a, **kw)

    monkeypatch.setattr(bcm, "run_case", spy)
    be = break_even(ic, inputs, {}, "product", PACK)
    assert be["status"] == "ok" and be["money_year"] == 2031

    # Only the named line moves: every other line is byte-equal across two trials.
    def others(case):
        return [
            (t.first_year, ln)
            for t in case.templates
            for ln in t.lines
            if ln.key != "product"
        ]

    assert len(seen) >= 2 and others(seen[0]) == others(seen[1])
    assert seen[0].assets == seen[1].assets
    monkeypatch.setattr(bcm, "run_case", real)
    solved = _inputs(_line(price=be["price"]), *inputs.lines[1:])
    _, r = _run(solved, ic)
    from services.finance.metrics import npv

    v = npv(ic.inputs.wacc_nominal, r.cash["project_post_tax"])
    assert abs(v) <= BREAK_EVEN_TOL * float(np.sum(r.op.lines["product"]))


def test_bc8_no_sign_change_in_the_bracket_is_refused_never_extrapolated():
    rich = _line(name="subsidy", category="other", unit="unit", quantity=1.0, price=1e5)
    be = break_even(_ic(), _inputs(_line(), rich), {}, "product", PACK)
    assert be["status"] == "break_even_not_bracketed" and be["price"] is None
    be = break_even(
        _ic(),
        _inputs(
            _line(), _line(name="staff", kind="opex", category="staff", unit="unit")
        ),
        {},
        "staff",
        PACK,
    )
    assert be["status"] == "break_even_line_not_revenue"
    be = break_even(_ic(), _inputs(_line()), {}, "nope", PACK)
    assert be["status"] == "break_even_line_not_revenue"


def test_bc8_npv_falling_with_price_is_not_bracketed(monkeypatch):
    """A kink where NPV falls with price over the whole bracket: no root is invented."""
    monkeypatch.setattr(bcm, "_npv_at", lambda *a, **k: -1.0 - a[-1])
    be = break_even(_ic(), _inputs(_line()), {}, "product", PACK)
    assert be["status"] == "break_even_not_bracketed"


# ── review fixes and the mutant survivors ───────────────────────────────────


def test_a_capex_share_of_another_capex_category_is_base_money():
    cont = _capex(
        name="contingency",
        category="other",
        unit="share",
        quantity=0.1,
        price=None,
        quantity_source="share_of:capex/equipment",
    )
    bc = build_business_case(
        _ic(), _inputs(_capex(), _capex(name="kit", price=400.0), cont), {}
    )
    a = {x.name: x.overnight_cost for x in bc.case.assets}
    assert a["contingency"] == pytest.approx(0.1 * 1000.0)


def test_a_capex_share_of_revenue_is_its_first_years_nominal_in_base_money():
    cap = _capex(
        name="dev",
        category="other",
        unit="share",
        quantity=0.5,
        price=None,
        quantity_source="share_of:revenue",
        start_year=2032,
    )
    bc = build_business_case(_ic(), _inputs(_line(), cap), {})
    dev = next(x for x in bc.case.assets if x.name == "dev")
    # 2032 revenue 500 × 1.02 (opex class), back to 2031 money at the capex rate 2 %.
    assert dev.overnight_cost == pytest.approx(0.5 * 500.0 * 1.02 / 1.02)


def test_capex_in_base_money_needs_no_capex_rate():
    esc = {k: v for k, v in ESC.items() if k != "capex"}
    bc = build_business_case(_ic(escalation=esc), _inputs(_capex()), {})
    assert next(a for a in bc.case.assets if a.name == "plant").overnight_cost == 600.0


def test_a_not_evaluated_linked_capex_stays_not_established_in_any_money_year():
    ln = _capex(
        unit="t",
        quantity=None,
        quantity_source="linked:served_product.nh3@1",
        money_year=2028,
    )
    bc = build_business_case(
        _ic(), _inputs(ln), {"plant": NotEvaluated("served_product.nh3", "stale")}
    )
    assert next(a for a in bc.case.assets if a.name == "plant").overnight_cost is None


def test_outputs_default_to_none_everywhere():
    ic, inputs = _ic(), _inputs(_line())
    assert (
        build_business_case(ic, inputs).hash
        == business_case_hash(ic, inputs)
        == build_business_case(ic, inputs, {}).hash
    )
    assert break_even(ic, inputs, None, "product", PACK)["status"] == "ok"


def test_the_hash_tells_not_evaluated_reasons_apart():
    ic = _ic()
    ln = _line(name="nh3", quantity=None, quantity_source="linked:served_product.nh3@1")
    a = business_case_hash(
        ic, _inputs(ln), {"nh3": NotEvaluated("served_product.nh3", "x")}
    )
    b = business_case_hash(
        ic, _inputs(ln), {"nh3": NotEvaluated("served_product.nh3", "y")}
    )
    assert a != b


def test_the_cash_bridge_is_not_established_without_its_rows():
    _, r = _run(_inputs(_line(price=200.0)))
    rows = dict(pnl(r).rows)
    rows["capex"] = None
    assert all(v is None for v in cash_bridge(rows).values())


def test_a_non_finite_kpi_reads_na():
    assert bcm._ok(float("inf")) == bcm.Kpi(None, "n/a", "not_finite")
    assert bcm._ok(float("nan")).value is None


def test_the_irr_reason_is_the_engines():
    ic = _ic(lines=(TemplateLine("fom", "fom", -20.0, "opex"),))
    ic = dataclasses.replace(
        ic, assets=(AssetFinance("pv", "Generator", 0.0, 25.0, carrier="solar"),)
    )
    _, r = _run(_inputs(), ic)
    assert kpis(r, pnl(r))["project_irr"].reason == "irr_not_established:no_sign_change"


def test_c4_a_difference_line_netting_to_zero_still_prices_its_volume():
    cfd = TemplateLine(
        "cfd",
        "cfd_settlement",
        0.0,
        CONTRACT_CLASS,
        indexation=0.0,
        price=50.0,
        price_qty_mwh=10.0,
    )
    ln = _line(
        name="exp",
        category="other",
        unit="MWh",
        quantity=None,
        quantity_source="linked:export.poc_grid@1",
    )
    s = Series("export.poc_grid", "MWh", {None: 10.0}, {})
    with pytest.raises(DoubleCount) as e:
        build_business_case(_ic(lines=(cfd,)), _inputs(ln), {"exp": s})
    assert e.value.stream == "cfd_settlement"


# ── GK B (49) #1404 NOT OK items ────────────────────────────────────────────


def _strict(k):
    json.dumps(dataclasses.asdict(k), allow_nan=False)


@pytest.mark.parametrize(
    "capacity",
    [{"pv": math.inf}, {"pv": math.nan}, {"pv": 100.0, "battery": -99.0}, {"pv": 0.0}],
)
def test_item1_a_non_finite_or_non_positive_capacity_is_not_established(capacity):
    _, r = _run(_inputs(_line()))
    k = kpis(r, pnl(r), capacity=capacity)
    for name in ("revenue_per_capacity_gross", "revenue_per_capacity_net"):
        assert k[name].status == "not_established" and k[name].value is None
        assert k[name].basis["capacity"] is None
    for v in k.values():
        _strict(v)


def test_item2_a_tiny_revenue_gives_no_infinite_margin():
    tiny = _line(unit="unit", quantity=1.0, price=1e-310)
    ic = _ic(lines=(TemplateLine("fom", "fom", -20.0, "opex"),))
    _, r = _run(_inputs(tiny), ic)
    p = pnl(r)
    assert any(v != 0.0 for v in p.rows["revenue"])
    assert all(v is None or math.isfinite(v) for v in p.rows["ebitda_margin"])
    k = kpis(r, p)
    for v in k.values():
        _strict(v)


def test_item3_an_overflowing_line_is_not_established_never_inf():
    huge = _line(quantity=1e200, price=1e200)
    bc, r = _run(_inputs(huge))
    amounts = [
        ln.amount for t in bc.case.templates for ln in t.lines if ln.key == "product"
    ]
    assert amounts and all(a is None for a in amounts)
    assert "line_not_established:product" in r.op.reasons["operating"]
    for row in pnl(r).rows.values():
        if isinstance(row, np.ndarray):
            assert np.isfinite(row).all()
    big = _capex(quantity=1e200, price=1e200)
    bc = build_business_case(_ic(), _inputs(big), {})
    assert next(a for a in bc.case.assets if a.name == "plant").overnight_cost is None


def _brentq_at(x, converged=True):
    from types import SimpleNamespace

    return lambda f, lo, hi, **kw: (x, SimpleNamespace(converged=converged))


def test_item6_a_rerun_outside_the_tolerance_is_not_converged(monkeypatch):
    monkeypatch.setattr(bcm, "_npv_at", lambda *a: a[-1] - 1.2)
    monkeypatch.setattr(bcm, "brentq", _brentq_at(1.3))
    be = break_even(_ic(), _inputs(_line()), {}, "product", PACK)
    assert be["status"] == "break_even_not_converged" and be["price"] is None


def test_item6_a_none_inside_the_bracket_is_not_established_never_a_500(monkeypatch):
    def f(*a):
        s = a[-1]
        return s - 1.2 if s in (0.0, 1.0, 1.5) else None

    monkeypatch.setattr(bcm, "_npv_at", f)
    be = break_even(_ic(), _inputs(_line()), {}, "product", PACK)
    assert be["status"] == "break_even_not_established"


def test_item6_brentq_not_converging_is_not_converged_never_a_500(monkeypatch):
    monkeypatch.setattr(bcm, "_npv_at", lambda *a: a[-1] - 1.2)
    monkeypatch.setattr(bcm, "brentq", _brentq_at(1.2, converged=False))
    be = break_even(_ic(), _inputs(_line()), {}, "product", PACK)
    assert be["status"] == "break_even_not_converged"


def test_item6_real_brentq_non_convergence_is_a_flag_not_an_exception(monkeypatch):
    """`disp=False`: SciPy's own maxiter stop is read from the flag."""
    from scipy.optimize import brentq as real

    def short(f, lo, hi, **kw):
        return real(f, lo, hi, **{**kw, "maxiter": 1})

    monkeypatch.setattr(bcm, "_npv_at", lambda *a: a[-1] ** 3 - 1.7)
    monkeypatch.setattr(bcm, "brentq", short)
    be = break_even(_ic(), _inputs(_line()), {}, "product", PACK)
    assert be["status"] == "break_even_not_converged"


def test_b_an_engine_runtime_error_inside_the_bracket_propagates(monkeypatch):
    """Only brentq's non-convergence is not_converged (GK B #1404 B)."""

    class EngineBug(RuntimeError):
        pass

    def f(*a):
        if a[-1] not in (0.0, 1.0, 1.5):
            raise EngineBug("boom")
        return a[-1] - 1.2

    monkeypatch.setattr(bcm, "_npv_at", f)
    with pytest.raises(EngineBug):
        break_even(_ic(), _inputs(_line()), {}, "product", PACK)


def test_a_a_refused_rerun_is_not_established(monkeypatch):
    monkeypatch.setattr(bcm, "_npv_at", lambda *a: a[-1] - 1.2)

    def refused(*a):
        raise FinanceRefused("staged_incentive_not_supported:plant", "x")

    monkeypatch.setattr(bcm, "_result_at", refused)
    be = break_even(_ic(), _inputs(_line()), {}, "product", PACK)
    assert be["status"] == "break_even_not_established"


@pytest.mark.parametrize(
    "lines",
    [
        (
            dict(name="a", unit="unit", quantity=1.0, price=1.5e308),
            dict(name="b", unit="unit", quantity=1.0, price=1.5e308),
        ),
        (dict(name="a", unit="unit", quantity=1.0, price=1.7e308),),
    ],
)
def test_c_an_engine_overflow_never_reaches_a_pnl_row(lines):
    """Two lines summing past float range, or one escalated past it (GK B #1404 C)."""
    _, r = _run(_inputs(*(_line(**kw) for kw in lines)))
    p = pnl(r, receivable_days=30.0)
    assert "revenue" in p.not_finite
    for row in list(p.rows.values()) + list(p.streams.values()):
        if isinstance(row, np.ndarray):
            assert np.isfinite(row).all()
        elif isinstance(row, list):
            assert all(v is None or math.isfinite(v) for v in row)
    k = kpis(r, p, capacity={"pv": 1.0})
    assert k["ebitda_margin_gross"].reason == "not_finite"
    for v in k.values():
        _strict(v)


def test_item7_a_zero_export_line_that_is_no_difference_line_prices_nothing():
    ic = _ic(
        lines=(
            TemplateLine("export", "energy_export", 0.0, "export"),
            TemplateLine("fom", "fom", -20.0, "opex"),
        )
    )
    ln = _line(
        name="exp",
        category="other",
        unit="MWh",
        quantity=None,
        quantity_source="linked:export.poc_grid@1",
    )
    s = Series("export.poc_grid", "MWh", {None: 10.0}, {})
    bc = build_business_case(ic, _inputs(ln), {"exp": s})
    assert any(ln.key == "exp" for t in bc.case.templates for ln in t.lines)


def test_item7_a_served_product_line_beside_lost_production_builds():
    """G3 (slice 06): the line builds and drops the bus's lost_production; never a
    double_count refusal. With no lost-production map to place the slack, it fails
    closed (`linked_output_missing`)."""
    from services.business_case.linked_outputs import LostProductionMap

    lp = TemplateLine(
        "asset:opex:Generator:__lost_nh3",
        "lost_production",
        -50.0,
        "fuel",
        source="asset",
        source_id="opex:Generator:__lost_nh3",
    )
    ic = _ic(lines=(lp, TemplateLine("fom", "fom", -20.0, "opex")))
    ln = _line(name="nh3", quantity=None, quantity_source="linked:served_product.nh3@1")
    s = Series("served_product.nh3", "t", {None: 100.0}, {})
    with pytest.raises(LinkedOutputMissing):
        build_business_case(ic, _inputs(ln), {"nh3": s})
    lpm = LostProductionMap(
        slack_bus={"__lost_nh3": "nh3"},
        load_bus={},
        share={"__lost_nh3": {}},
        unread={},
    )
    bc = build_business_case(ic, _inputs(ln), {"nh3": s}, lpm)
    # Every operating year (the construction year carries no line).
    keys = {ln.key for t in bc.case.templates if t.first_year >= 2031 for ln in t.lines}
    assert "nh3" in keys and lp.key not in keys


def test_item8_a_revenue_line_named_like_an_ic_asset_builds():
    bc = build_business_case(_ic(), _inputs(_line(name="pv")), {})
    assert any(ln.key == "pv" for t in bc.case.templates for ln in t.lines)


def test_a_linked_line_without_outputs_is_refused_and_hashes_with_none():
    ic = _ic()
    inputs = _inputs(
        _line(name="nh3", quantity=None, quantity_source="linked:served_product.nh3@1")
    )
    with pytest.raises(LinkedOutputMissing):
        build_business_case(ic, inputs)
    assert business_case_hash(ic, inputs) == business_case_hash(ic, inputs, {})
    assert break_even(ic, _inputs(_line()), None, "product", PACK)["status"] == "ok"


# ── mutants.py survivors: the build ─────────────────────────────────────────

_NE_NH3 = {"nh3": NotEvaluated("served_product.nh3", "stale")}


def _linked(**kw):
    return _line(
        name="nh3", quantity=None, quantity_source="linked:served_product.nh3@1", **kw
    )


def _royalty(**kw):
    base = dict(
        name="royalty",
        kind="opex",
        category="other",
        unit="share",
        quantity=0.1,
        price=None,
        quantity_source="share_of:revenue",
        escalation="opex",
    )
    base.update(kw)
    return _line(**base)


def test_a_share_line_is_in_each_years_template_once_and_only_in_its_span():
    bc = build_business_case(
        _ic(), _inputs(_line(), _royalty(start_year=2033, end_year=2034)), {}
    )
    by_year = {t.first_year: [ln.key for ln in t.lines] for t in bc.case.templates}
    for y in range(2031, 2036):
        assert by_year[y].count("royalty") == (1 if y in (2033, 2034) else 0), y
    _, r = _run(_inputs(_line(), _royalty(start_year=2033, end_year=2034)))
    v = r.op.lines["royalty"]
    for y in range(2031, 2036):
        want = -0.1 * 500.0 * 1.02 ** (y - 2031) if y in (2033, 2034) else 0.0
        assert v[_at(r, y)] == pytest.approx(want), y


def test_a_share_of_opex_is_a_cost_on_a_cost_base():
    staff = _line(
        name="staff", kind="opex", category="staff", unit="unit", quantity=2.0,
        price=30.0,
    )  # fmt: skip
    ovh = _royalty(name="ovh", quantity_source="share_of:opex/staff")
    _, r = _run(_inputs(_line(), staff, ovh))
    for y in range(2031, 2036):
        assert r.op.lines["ovh"][_at(r, y)] == pytest.approx(
            -0.1 * 60.0 * 1.02 ** (y - 2031)
        )


def test_a_share_of_a_not_established_base_is_not_established_never_a_crash():
    capex_share = _capex(
        name="dev",
        category="other",
        unit="share",
        quantity=0.5,
        price=None,
        quantity_source="share_of:revenue",
    )
    bc = build_business_case(
        _ic(), _inputs(_linked(), _royalty(quantity_source="share_of:revenue"),
                       capex_share),
        _NE_NH3,
    )  # fmt: skip
    assert next(a for a in bc.case.assets if a.name == "dev").overnight_cost is None
    amounts = [
        ln.amount for t in bc.case.templates for ln in t.lines if ln.key == "royalty"
    ]
    assert amounts and all(a is None for a in amounts)


def test_a_capex_share_base_is_its_kind_and_category_only():
    cont = _capex(
        name="contingency",
        category="other",
        unit="share",
        quantity=0.1,
        price=None,
        quantity_source="share_of:capex/equipment",
    )
    inputs = _inputs(
        _line(), _capex(), _capex(name="kit", price=400.0, category="other"), cont
    )
    bc = build_business_case(_ic(), inputs, {})
    a = {x.name: x.overnight_cost for x in bc.case.assets}
    assert a["contingency"] == pytest.approx(0.1 * 600.0)


def test_an_opex_share_of_capex_reads_its_kind_and_category_only():
    upkeep = _royalty(
        name="upkeep",
        category="maintenance",
        quantity=0.02,
        quantity_source="share_of:capex/equipment",
        escalation="tariff",
    )
    other = _capex(name="kit", price=400.0, category="other")
    _, r = _run(_inputs(_line(), _capex(), other, upkeep))
    for y in range(2031, 2036):
        assert r.op.lines["upkeep"][_at(r, y)] == pytest.approx(
            -0.02 * 600.0 * 1.03 ** (y - 2031)
        )


def test_a_bc_line_without_a_money_year_is_in_base_money_on_a_template_in_another():
    ic = _ic()
    ic = dataclasses.replace(
        ic,
        templates=tuple(dataclasses.replace(t, money_year=2029) for t in ic.templates),
    )
    _, r = _run(_inputs(_line()), ic)
    for y in range(2031, 2036):
        assert r.op.lines["product"][_at(r, y)] == pytest.approx(
            500.0 * 1.02 ** (y - 2031)
        )


def test_a_capex_at_cod_is_no_stage_and_a_later_one_gives_every_asset_its_cod():
    ic = _ic()
    bc = build_business_case(ic, _inputs(_capex()), {})
    assert bc.case.asset_cod == {} and ic.asset_cod == {}
    bc = build_business_case(ic, _inputs(_capex(start_year=2031)), {})
    assert bc.case.asset_cod == {}
    bc = build_business_case(ic, _inputs(_capex(start_year=2033)), {})
    assert bc.case.asset_cod == {
        "pv": date(2031, 1, 1),
        "battery": date(2031, 1, 1),
        "plant": date(2033, 1, 1),
    }


def test_a_refresh_of_a_not_established_capex_adds_no_replacement():
    ln = _capex(
        unit="t",
        quantity=None,
        quantity_source="linked:served_product.nh3@1",
        refresh_years=2.0,
        name="nh3",
    )
    bc = build_business_case(_ic(), _inputs(ln), _NE_NH3)
    assert bc.case.inputs.replacement_capex == []
    assert next(a for a in bc.case.assets if a.name == "nh3").overnight_cost is None


def test_the_hash_is_the_domain_the_ic_and_the_inputs_exactly():
    ic = _ic()
    inputs = _inputs(_line(), preset="eh_site@1", receivable_days=30.0)
    assert bcm.HASH_DOMAIN == "business_case/v1"
    blob = {
        "domain": "business_case/v1",
        "ic": _fallback_hash(ic),
        "preset": "eh_site@1",
        "receivable_days": 30.0,
        # Unset fields from BC 07 stay out, so older digests are byte-equal (GK B P1).
        "lines": [
            ln.model_dump(
                mode="json",
                exclude={
                    "hint",
                    "linked_share",
                    "linked_share_by_year",
                    "default_units",
                    "derating",
                    # BC 18: unset, or set where no year of the line is scaled.
                    "volume_class",
                },
            )
            for ln in inputs.lines
        ],
        "bound": {},
    }

    def digest(b):
        raw = json.dumps(b, sort_keys=True, default=str)
        return hashlib.sha256(raw.encode()).hexdigest()[:32]

    h = business_case_hash(ic, inputs)
    assert h == digest(blob)
    for drop in ("domain", "ic"):
        assert h != digest({k: v for k, v in blob.items() if k != drop})
    assert h != business_case_hash(_ic(wacc_nominal=0.08), inputs)


# ── mutants.py survivors: the cash bridge and the P&L ───────────────────────


def _bridge_rows(**over):
    a = lambda *v: np.array(v, dtype=float)  # noqa: E731
    rows = dict(
        ebitda=a(0, 10, 20),
        terminal=a(0, 0, 5),
        capex=a(100, 0, 0),
        stage_capex=a(0, 1, 0),
        replacement=a(0, 0, 2),
        grant=a(3, 0, 0),
        tax=a(0, 4, 6),
        credits=a(0, 1, 1),
        tax_equity=a(0, 5, 7),
        debt_established=True,
        fees=a(1, 0, 0),
        debt_service=a(0, 3, 3),
        draws=a(60, 0, 0),
        reserve_interest=a(0, 0.5, 0.5),
        dsra_funding=a(0, 1, 0),
    )
    rows.update(over)
    return rows


def test_the_cash_bridge_hand_checked_and_each_post_tax_row_needs_its_inputs():
    out = cash_bridge(_bridge_rows())
    pre = [-97.0, 9.0, 23.0]  # ebitda + terminal - capex - stage - repl + grant
    np.testing.assert_allclose(out["project_pre_tax"], pre)
    np.testing.assert_allclose(out["project_post_tax"], [-97.0, 6.0, 18.0])
    eq = [-97.0 - 1 + 60, 9.0 - 3 + 0.5 - 1, 23.0 - 3 + 0.5]
    np.testing.assert_allclose(out["equity_pre_tax"], eq)
    np.testing.assert_allclose(
        out["equity_post_tax"], [eq[0] - 0 + 0, eq[1] - 5 + 1, eq[2] - 7 + 1]
    )
    # No credits row: neither post-tax series is made up.
    out = cash_bridge(_bridge_rows(credits=None))
    assert out["project_pre_tax"] is not None and out["equity_pre_tax"] is not None
    assert out["project_post_tax"] is None and out["equity_post_tax"] is None
    # No tax row: project post-tax is not established, equity's own tax still ties.
    out = cash_bridge(_bridge_rows(tax=None))
    assert out["project_post_tax"] is None and out["equity_post_tax"] is not None
    out = cash_bridge(_bridge_rows(tax_equity=None))
    assert out["project_post_tax"] is not None
    assert out["equity_pre_tax"] is not None and out["equity_post_tax"] is None
    # No debt: no equity series at all, whatever the tax rows hold.
    out = cash_bridge(_bridge_rows(debt_established=False))
    assert out["equity_pre_tax"] is None and out["equity_post_tax"] is None
    assert out["project_post_tax"] is not None


def test_working_capital_is_receivable_days_of_revenue_released_in_the_last_year():
    _, r = _run(_inputs(_line()))
    p = pnl(r, receivable_days=36.5)  # a tenth of the revenue
    rev = r.op.revenue
    level = rev / 10.0
    want = -np.diff(level, prepend=0.0)
    want[-1] += level[-1]
    np.testing.assert_allclose(p.rows["working_capital_change"], want)
    assert p.rows["working_capital_change"][_at(r, 2031)] == pytest.approx(
        -rev[_at(r, 2031)] / 10.0
    )
    assert float(np.sum(p.rows["working_capital_change"])) == pytest.approx(0.0)
    np.testing.assert_allclose(
        p.rows["project_after_working_capital"],
        p.rows["project_post_tax"] + p.rows["working_capital_change"],
    )


def test_the_stage_capex_row_is_the_engines_and_zero_without_a_stage():
    _, r = _run(_inputs(_line(), _capex(start_year=2033)))
    p = pnl(r)
    assert p.rows["stage_capex"].max() > 0.0
    np.testing.assert_array_equal(p.rows["stage_capex"], r.op.stage_capex)
    _, r = _run(_inputs(_line(), _capex()))
    p = pnl(r)
    np.testing.assert_array_equal(p.rows["stage_capex"], np.zeros(len(_years(r))))


def test_ebit_and_net_income_need_every_part_and_the_tax():
    _, ok = _run(_inputs(_line(), _capex()))
    base = pnl(ok).rows
    np.testing.assert_allclose(
        base["ebit"], base["ebitda"] + base["terminal"] - base["depreciation"]
    )
    np.testing.assert_allclose(base["net_income"], base["ebit"] - base["tax"])
    # Each part missing alone (the engine's own results state this per section).
    no_terminal = pnl(dataclasses.replace(ok, terminal=None)).rows
    assert no_terminal["ebit"] is None and no_terminal["tax"] is not None
    assert no_terminal["net_income"] is None
    _, ne = _run(_inputs(_linked()), outputs=_NE_NH3)
    no_ebitda = pnl(dataclasses.replace(ok, op=ne.op)).rows
    assert no_ebitda["ebitda"] is None and no_ebitda["terminal"] is not None
    assert no_ebitda["depreciation"] is not None and no_ebitda["ebit"] is None
    no_dep = dataclasses.replace(
        ok, tax_unlevered=dataclasses.replace(ok.tax_unlevered, depreciation={})
    )
    assert pnl(no_dep).rows["ebit"] is None
    # EBIT present, tax not: net income is not established.
    no_tax = dataclasses.replace(
        ok, tax_unlevered=dataclasses.replace(ok.tax_unlevered, total_liability=None)
    )
    rows = pnl(no_tax).rows
    assert rows["ebit"] is not None and rows["tax"] is None
    assert rows["net_income"] is None
    # EBIT absent, tax present.
    assert no_terminal["tax"] is not None and no_terminal["net_income"] is None


def test_working_capital_needs_revenue_and_after_wc_needs_the_post_tax_row():
    _, ne = _run(_inputs(_linked()), outputs=_NE_NH3)
    p = pnl(ne, receivable_days=30.0)
    assert p.rows["revenue"] is None and p.rows["working_capital_change"] is None
    _, r = _run(_inputs(_line(), _capex(life_years=7.5)))  # tax not established (Q3)
    p = pnl(r, receivable_days=30.0)
    assert p.rows["working_capital_change"] is not None
    assert p.rows["project_post_tax"] is None
    assert p.rows["project_after_working_capital"] is None
    assert p.rows["equity_after_working_capital"] is None
    _, ok = _run(_inputs(_line()))
    p = pnl(ok)
    assert p.rows["working_capital_change"] is None
    assert p.rows["project_post_tax"] is not None
    assert p.rows["project_after_working_capital"] is None
    assert p.rows["equity_after_working_capital"] is None


# ── mutants.py survivors: the KPIs ──────────────────────────────────────────


def test_the_npv_irr_and_payback_kpis_are_the_engines_numbers():
    _, r = _run(_inputs(_line(price=100.0), _capex()))
    k, m = kpis(r, pnl(r)), r.metrics
    assert k["project_npv"] == Kpi(m["project_post_tax_npv"], "ok", None, "USD")
    assert k["equity_npv"] == Kpi(m["equity_post_tax_npv"], "ok", None, "USD")
    assert k["project_irr"] == Kpi(m["project_post_tax_irr"], "ok")
    assert k["equity_irr"] == Kpi(m["equity_post_tax_irr"], "ok")
    assert k["payback_years"] == Kpi(m["payback_years"], "ok", None, "years")
    _, r = _run(_inputs(_line(), _capex()))
    assert r.metrics.get("payback_years") is None
    assert kpis(r, pnl(r))["payback_years"] == Kpi(None, "n/a", "never_recovers")


def test_a_missing_rate_names_its_own_rate():
    _, r = _run(_inputs(_line()), _ic(wacc_nominal=None))
    k = kpis(r, pnl(r))
    assert k["project_npv"] == Kpi(
        None, "not_established", "wacc_nominal_missing", "USD"
    )
    assert k["equity_npv"].status == "ok"
    _, r = _run(_inputs(_line()), _ic(cost_of_equity=None))
    k = kpis(r, pnl(r))
    assert k["equity_npv"] == Kpi(
        None, "not_established", "cost_of_equity_missing", "USD"
    )
    assert k["project_npv"].status == "ok"


def test_a_section_not_established_gives_its_reasons_in_the_kpi():
    _, r = _run(_inputs(_line(), _capex(life_years=7.5)))
    why = ", ".join(r.reasons["tax"])
    assert why.startswith("tax_input_missing:depreciation_class:plant")
    k = kpis(r, pnl(r))
    for name in ("project_npv", "project_irr", "equity_npv", "payback_years"):
        assert k[name].status == "not_established", name
        assert k[name].reason == f"tax_not_established: {why}", name
    # A section without reasons names only itself.
    _, ne = _run(_inputs(_linked()), outputs=_NE_NH3)
    assert kpis(ne, pnl(ne))["project_npv"].reason == "operating_not_established"


def test_a_case_without_revenue_has_no_margin_and_says_why():
    ic = _ic(lines=(TemplateLine("bill", "energy_import", -300.0, "tariff"),))
    _, r = _run(_inputs(), ic)
    k = kpis(r, pnl(r))
    assert k["ebitda_margin_gross"] == Kpi(None, "n/a", "no_revenue")
    assert k["ebitda_margin_net"] == Kpi(None, "n/a", "no_revenue")


def test_a_kpi_without_its_revenue_or_its_ebitda_is_not_established():
    _, r = _run(_inputs(_line()))
    p = pnl(r)
    for gone in ("revenue", "ebitda"):
        q = dataclasses.replace(p, rows={**p.rows, gone: None})
        k = kpis(r, q, capacity={"pv": 1.0})
        for name in (
            "ebitda_margin_gross",
            "ebitda_margin_net",
            "revenue_per_capacity_gross",
            "revenue_per_capacity_net",
        ):
            assert k[name] == Kpi(None, "not_established", "not_established"), (
                gone,
                name,
            )


def test_a_capacity_that_is_not_a_number_is_not_stated():
    _, r = _run(_inputs(_line()))
    k = kpis(r, pnl(r), capacity={"pv": "5"})
    for name in ("revenue_per_capacity_gross", "revenue_per_capacity_net"):
        assert k[name].status == "not_established"
        assert k[name].reason == "capacity_not_stated"
        assert k[name].basis["capacity"] is None


# ── mutants.py survivors: break-even ────────────────────────────────────────

from services.finance.business_case import Kpi  # noqa: E402

_BE_BASIS = "project_post_tax_npv@wacc_nominal"


def test_break_even_always_returns_every_key_and_the_lines_money_year():
    def keys(be):
        assert set(be) == {"status", "price_scale", "price", "money_year", "basis"}
        assert be["basis"] == _BE_BASIS
        return be

    be = keys(break_even(_ic(), _inputs(_line()), {}, "nope", PACK))
    assert be == {
        "status": "break_even_line_not_revenue",
        "price_scale": None,
        "price": None,
        "money_year": None,
        "basis": _BE_BASIS,
    }
    rich = _line(name="subsidy", category="other", unit="unit", quantity=1.0, price=1e5)
    be = keys(break_even(_ic(), _inputs(_line(), rich), {}, "product", PACK))
    assert be["status"] == "break_even_not_bracketed"
    assert be["price_scale"] is None and be["price"] is None
    assert be["money_year"] == 2031
    be = keys(break_even(_ic(), _inputs(_line(money_year=2028)), {}, "product", PACK))
    assert be["status"] == "ok" and be["money_year"] == 2028
    be = keys(break_even(_ic(), _inputs(_line()), {}, "product", PACK))
    assert be["status"] == "ok" and be["money_year"] == 2031


def test_a_share_revenue_line_has_no_break_even_price():
    share = _line(
        name="grant_rev",
        category="by_product",
        unit="share",
        quantity=0.1,
        price=None,
        quantity_source="share_of:capex",
    )
    be = break_even(_ic(), _inputs(_capex(), share), {}, "grant_rev", PACK)
    assert be["status"] == "break_even_line_not_revenue"


def test_break_even_scales_every_price_cell_by_the_scale():
    ln = _line(price=None, price_by_year={y: 50.0 for y in range(2031, 2036)})
    ic = _ic()
    be = break_even(ic, _inputs(ln), {}, "product", PACK)
    assert be["status"] == "ok" and be["price"] is None
    s = be["price_scale"]
    assert 0.0 < s < 1e4 and s != 1.0
    solved = _line(price=None, price_by_year={y: 50.0 * s for y in range(2031, 2036)})
    assert bcm._npv_at(ic, _inputs(solved), {}, 0, PACK, None, 1.0) == pytest.approx(
        0.0, abs=1e-3
    )
    # The mixed line: the base price and its cell scale together.
    mixed = _line(price=50.0, price_by_year={2033: 70.0})
    be = break_even(ic, _inputs(mixed), {}, "product", PACK)
    assert be["status"] == "ok" and be["price"] == pytest.approx(
        50.0 * be["price_scale"]
    )
    solved = _line(price=be["price"], price_by_year={2033: 70.0 * be["price_scale"]})
    assert bcm._npv_at(ic, _inputs(solved), {}, 0, PACK, None, 1.0) == pytest.approx(
        0.0, abs=1e-3
    )


def test_break_even_tries_scales_up_to_the_maximum_and_no_further():
    ic = _ic()
    s1 = break_even(ic, _inputs(_line()), {}, "product", PACK)["price_scale"]
    top = max(s for s in (1.5**k for k in range(60)) if s <= bcm.BREAK_EVEN_MAX_SCALE)
    assert top < bcm.BREAK_EVEN_MAX_SCALE < top * 1.5
    for target, status in ((0.6 * top, "ok"), (1.2 * top, "break_even_not_bracketed")):
        be = break_even(
            ic, _inputs(_line(price=50.0 * s1 / target)), {}, "product", PACK
        )
        assert be["status"] == status, target
        if status == "ok":
            assert be["price_scale"] == pytest.approx(target, rel=1e-6)
        else:
            assert be["price"] is None and be["price_scale"] is None


def _rerun_stub(monkeypatch, *, series, at, v):
    """A break-even whose solved scale is `at`, its re-run NPV `v` and the line's
    re-run series `series` (None: the line is not in the re-run)."""
    from types import SimpleNamespace

    monkeypatch.setattr(bcm, "brentq", _brentq_at(at))
    monkeypatch.setattr(bcm, "_npv_at", lambda *a: v if a[-1] == at else a[-1] - 1.2)
    lines = {} if series is None else {"product": series}
    monkeypatch.setattr(
        bcm, "_result_at", lambda *a: SimpleNamespace(op=SimpleNamespace(lines=lines))
    )
    return break_even(_ic(), _inputs(_line()), {}, "product", PACK)


def test_c7_the_rerun_tolerance_is_relative_to_the_lines_revenue_and_inclusive(
    monkeypatch,
):
    series = np.array([400.0, 600.0])
    bound = BREAK_EVEN_TOL * max(abs(float(np.sum(series))), 1.0)
    assert bound > BREAK_EVEN_TOL  # the revenue scales the tolerance
    be = _rerun_stub(monkeypatch, series=series, at=7.0, v=bound)
    assert be["status"] == "ok" and be["price_scale"] == 7.0
    be = _rerun_stub(monkeypatch, series=series, at=7.0, v=-bound)
    assert be["status"] == "ok"
    be = _rerun_stub(monkeypatch, series=series, at=7.0, v=np.nextafter(bound, 1.0))
    assert be["status"] == "break_even_not_converged" and be["price"] is None


def test_c7_a_rerun_without_its_npv_or_its_line_is_not_established(monkeypatch):
    series = np.array([400.0, 600.0])
    be = _rerun_stub(monkeypatch, series=series, at=7.0, v=None)
    assert be["status"] == "break_even_not_established" and be["price"] is None
    be = _rerun_stub(monkeypatch, series=None, at=7.0, v=0.0)
    assert be["status"] == "break_even_not_established" and be["price"] is None


# ── BC 15: the lease-up volume factor (ruling 6) ─────────────────────────────

_NH3 = dict(name="nh3", quantity=None, quantity_source="linked:served_product.nh3@1")
_NH3_OUT = {"nh3": Series("served_product.nh3", "t", {None: 100.0}, {})}
_OPS = range(2031, 2036)


def _no_export_ic():
    return _ic(
        lines=(
            TemplateLine("bill", "energy_import", -300.0, "tariff"),
            TemplateLine("vom", "vom", -40.0, "opex"),
            TemplateLine("fom", "fom", -20.0, "opex"),
            TemplateLine("export", "energy_export", 0.0, "export"),
        )
    )


def _lease_case(factor=None, *lines, nh3=None):
    kw = {} if factor is None else {"volume_factor_by_year": factor}
    return _inputs(_line(**_NH3, price=400.0, **(nh3 or {})), *lines, **kw)


def _amount(bc, key, year):
    (t,) = [t for t in bc.case.templates if t.first_year == year]
    (ln,) = [x for x in t.lines if x.key == key]
    return ln.amount


@pytest.mark.parametrize(
    "factor", [None, {}, {y: 1.0 for y in _OPS}, {2020: 0.3, 2099: 0.0}]
)
def test_bc15_full_volume_leaves_the_case_its_hash_and_results_unchanged(factor):
    """Default 100 % (absent, empty, every year 1.0, or only years outside the horizon)
    builds the same templates, hash, P&L and KPIs as a case without the field."""
    ic = _ic()
    ref_bc, ref = _run(_lease_case(None), ic=ic, outputs=_NH3_OUT)
    bc, r = _run(_lease_case(factor), ic=ic, outputs=_NH3_OUT)
    assert bc.hash == ref_bc.hash
    assert bc.case.templates == ref_bc.case.templates
    assert list(pnl(r).rows) == list(pnl(ref).rows)
    for k, v in pnl(ref).rows.items():
        np.testing.assert_array_equal(pnl(r).rows[k], v)
    assert kpis(r, pnl(r)) == kpis(ref, pnl(ref))


def test_bc15_a_year_below_full_volume_scales_revenue_and_dispatched_costs_together():
    ic = _no_export_ic()
    share = _line(
        name="royalty",
        kind="opex",
        category="other",
        unit="share",
        quantity=0.1,
        price=None,
        quantity_source="share_of:revenue",
        escalation="opex",
    )
    cap = _line(
        name="capacity",
        category="capacity_payment",
        unit="kW_year",
        quantity=None,
        quantity_source="linked:capacity.pv@1",
        price=5.0,
        derating=1.0,
    )
    outs = {**_NH3_OUT, "capacity": Series("capacity.pv", "kW_year", {None: 50.0}, {})}
    _, full = _run(_lease_case(None, cap, share), ic=ic, outputs=outs)
    _, half = _run(_lease_case({2032: 0.5}, cap, share), ic=ic, outputs=outs)
    i, j = _at(full, 2032), _at(full, 2033)
    lines, ref = half.op.lines, full.op.lines
    # Scaled in 2032 only: linked served volume and the dispatched IC rows.
    for key in ("nh3", "bill", "vom"):
        assert lines[key][i] == pytest.approx(0.5 * ref[key][i], rel=1e-12)
        assert lines[key][j] == ref[key][j]
    # Never scaled: fixed IC rows and installed capacity.
    for key in ("fom", "capacity"):
        np.testing.assert_array_equal(lines[key], ref[key])
    # C4: the share follows its scaled base once: f, never f² (0.5 vs 0.25).
    rev_full = ref["nh3"][i] + ref["capacity"][i]
    rev_half = 0.5 * ref["nh3"][i] + ref["capacity"][i]
    assert lines["royalty"][i] == pytest.approx(
        ref["royalty"][i] * rev_half / rev_full, rel=1e-12
    )
    np.testing.assert_allclose(
        lines["royalty"], -0.1 * (lines["nh3"] + lines["capacity"]), rtol=1e-12
    )


def test_bc15_c4_a_linked_line_books_quantity_times_sold_share_times_factor():
    s, f = 0.6, 0.35
    bc, _ = _run(
        _lease_case({2032: f}, nh3={"linked_share": s}),
        ic=_no_export_ic(),
        outputs=_NH3_OUT,
    )
    assert _amount(bc, "nh3", 2032) == 100.0 * s * f * 400.0
    assert _amount(bc, "nh3", 2033) == 100.0 * s * 400.0
    assert _amount(bc, "bill", 2032) == -300.0 * f
    assert _amount(bc, "vom", 2032) == -40.0 * f
    assert _amount(bc, "fom", 2032) == -20.0


def test_bc15_c6_uneven_factors_scale_each_year_by_its_own():
    fs = {2031: 0.3, 2032: 0.7, 2033: 1.0}
    bc, _ = _run(_lease_case(fs), ic=_no_export_ic(), outputs=_NH3_OUT)
    for y in _OPS:
        f = fs.get(y, 1.0)
        want = 100.0 * 400.0 if f == 1.0 else 100.0 * f * 400.0
        assert _amount(bc, "nh3", y) == want, y
        assert _amount(bc, "bill", y) == (-300.0 if f == 1.0 else -300.0 * f), y


def test_bc15_zero_volume_books_no_served_volume_and_no_dispatched_cost():
    _, r = _run(_lease_case({2031: 0.0}), ic=_no_export_ic(), outputs=_NH3_OUT)
    i = _at(r, 2031)
    for key in ("nh3", "bill", "vom"):
        assert r.op.lines[key][i] == 0.0
    assert r.op.lines["fom"][i] != 0.0


def test_bc15_c2_the_hash_moves_only_for_an_operating_year_below_full_volume():
    ic = _no_export_ic()

    def h(f):
        return _run(_lease_case(f), ic=ic, outputs=_NH3_OUT)[0].hash

    base = h(None)
    # Both parts hold: each in-horizon year and value below 1 is its own digest.
    assert len({base, h({2031: 0.5}), h({2031: 0.6}), h({2032: 0.5})}) == 4
    # Only "below 1" holds (a year outside the horizon): no move.
    assert h({2030: 0.5}) == h({2036: 0.5}) == base
    # Only "in the horizon" holds (f = 1 there): no move.
    assert h({2031: 1.0, 2035: 1.0}) == base


def test_bc15_q1_a_typed_operating_line_refuses_under_a_factor_below_full():
    typed = _line(name="service", category="service_fee", quantity=1.0)
    with pytest.raises(VolumeFactorTypedLine) as e:
        _run(_lease_case({2032: 0.5}, typed), ic=_no_export_ic(), outputs=_NH3_OUT)
    assert e.value.field == "lines[1].volume_class"
    inputs = _lease_case(
        {2032: 0.5}, typed, _line(name="o2", kind="opex", category="staff")
    )
    found = inputs.refusals(horizon=(2031, 2035), base_year=2031)
    assert [x.field for x in found if x.kind == "volume_factor_typed_line"] == [
        "lines[1].volume_class",
        "lines[2].volume_class",
    ]
    # Not when the factor is 1 in its span, nor outside it, nor for capex, nor for a
    # year outside the operating years (ignored, never both ignored and refused: C3).
    # The first and last operating years count (the horizon bounds are inclusive).
    for edge in (2031, 2035):
        found = _lease_case({edge: 0.5}, typed).refusals(
            horizon=(2031, 2035), base_year=2031
        )
        assert [x.kind for x in found] == ["volume_factor_typed_line"], edge
    later = typed.model_copy(update={"start_year": 2033})
    for case in (
        _lease_case({2032: 1.0}, typed),
        _lease_case({2032: 0.5}, later),
        _lease_case({2032: 0.5}, _capex()),
        _lease_case({2030: 0.5, 2036: 0.5}, typed),
    ):
        assert not [
            x
            for x in case.refusals(horizon=(2031, 2035), base_year=2031)
            if x.kind == "volume_factor_typed_line"
        ]


def test_bc15_n1_a_pre_cod_year_on_a_typed_line_is_ignored_never_refused():
    """GK B2 N1: a typed line that starts before COD, with its only factor below 1 in
    that pre-COD year, does not refuse for lease-up; the report names the year as
    ignored."""
    early = _line(name="service", category="service_fee", quantity=1.0, start_year=2029)
    case = _lease_case({2029: 0.5}, early)
    kinds = [x.kind for x in case.refusals(horizon=(2031, 2035), base_year=2031)]
    assert "volume_factor_typed_line" not in kinds
    shown = bcm.volume_factor_display(case, _OPS)
    assert shown == {"volume_factor_ignored": [2029]}


def test_bc15_n2_a_demand_charge_row_scales_with_the_factor():
    ic = _ic(
        lines=(
            TemplateLine("peak", "demand_charge", -80.0, "tariff"),
            TemplateLine("fom", "fom", -20.0, "opex"),
        )
    )
    bc, _ = _run(_lease_case({2032: 0.5}), ic=ic, outputs=_NH3_OUT)
    assert _amount(bc, "peak", 2032) == -40.0
    assert _amount(bc, "peak", 2033) == -80.0
    assert _amount(bc, "fom", 2032) == -20.0


def test_bc15_c5_an_undetermined_ic_row_refuses_only_where_nonzero_and_below_full():
    """A generation-side row whose response to the served volume is unknown refuses
    under a factor below 100 % (fail closed) in a year it is non-zero."""
    with pytest.raises(VolumeFactorUnclassified) as e:
        _run(_lease_case({2032: 0.5}), outputs=_NH3_OUT)  # export 120 every year
    assert e.value.field == "energy_export"
    assert e.value.kind == "volume_factor_unclassified"
    rows = lambda x: (  # noqa: E731
        TemplateLine("bill", "energy_import", -300.0, "tariff"),
        TemplateLine("export", "energy_export", x, "export"),
    )
    ic = dataclasses.replace(
        _ic(),
        templates=(
            Template(2031, rows(120.0), energy_mwh={"pv": 10.0}),
            Template(2033, rows(0.0), energy_mwh={"pv": 10.0}),
        ),
    )
    # Below 1 where the row is zero: builds.
    _run(_lease_case({2034: 0.5}), ic=ic, outputs=_NH3_OUT)
    # Non-zero where the factor is 1: builds.
    _run(_lease_case({2031: 1.0, 2034: 0.5}), ic=ic, outputs=_NH3_OUT)
    # Both: refuses.
    with pytest.raises(VolumeFactorUnclassified):
        _run(_lease_case({2032: 0.5}), ic=ic, outputs=_NH3_OUT)


def test_bc15_a_value_the_solve_lacks_stays_not_established_under_a_factor():
    """A linked line with no value and an IC row with no amount stay None (LO-7)
    under a factor, never 0 and never an error; `_templates` without a factor is the
    IC as it was."""
    _, r = _run(
        _lease_case({2032: 0.5}),
        ic=_no_export_ic(),
        outputs={"nh3": NotEvaluated("served_product.nh3", "stale")},
    )
    assert "line_not_established:nh3" in r.op.reasons["operating"]
    gone = TemplateLine("bill", "energy_import", None, "tariff")
    assert bcm._ic_scaled(gone, 0.5).amount is None
    ic = _no_export_ic()
    tl = bcm.build_timeline(ic)
    assert bcm._templates(ic, tl, {}) == bcm._templates(ic, tl, {}, lease_up={})


def test_bc15_an_unknown_ic_stream_or_linked_kind_refuses():
    ic = _ic(lines=(TemplateLine("x", "new_stream", -1.0, "opex"),))
    with pytest.raises(VolumeFactorUnclassified):
        bcm._templates(ic, bcm.build_timeline(ic), {}, lease_up={2031: 0.5})
    odd = _line(**{**_NH3, "quantity_source": "linked:new_kind.x@1"})
    with pytest.raises(VolumeFactorUnclassified):
        bcm._volume_line(odd)


def test_bc15_v3_every_stream_and_linked_kind_has_exactly_one_volume_class():
    from services.business_case.linked_outputs import READERS
    from services.finance.cashflow import BC_STREAM_CLASS

    ledger = set(STREAM_CLASS) - set(BC_STREAM_CLASS)
    assert set(bcm.STREAM_VOLUME_CLASS) == ledger
    # Each class pinned (GK B2 N2): a move between classes is a reviewed change.
    assert bcm.STREAM_VOLUME_CLASS == {
        "energy_import": "scale",
        "network_energy": "scale",
        "certificates": "scale",
        "tax": "scale",
        "demand_charge": "scale",
        "vom": "scale",
        "fuel": "scale",
        "lost_production": "scale",
        "energy_wholesale": "scale",
        "network_capacity": "fixed",
        "retail_fixed": "fixed",
        "fom": "fixed",
        "other": "fixed",
        "capex": "fixed",
        "lease": "fixed",
        "eaas_fee": "fixed",
        "dr_availability": "fixed",
        "energy_export": "undetermined",
        "ppa_settlement": "undetermined",
        "cfd_settlement": "undetermined",
        "ancillary": "undetermined",
        "dr_activation": "undetermined",
    }
    assert bcm.VOLUME_KINDS == {
        "served_product",
        "served_h2",
        "shipped",
        "derived_o2",
        "served_load",
        "it_energy",
        "contracted_it_kw",
    }
    assert bcm.FIXED_KINDS == {"capacity", "it_mw_added", "gpus_added"}
    assert bcm.UNDETERMINED_KINDS == {"export"}
    kinds = {k for r in READERS.values() for k in r}
    sets = (bcm.VOLUME_KINDS, bcm.FIXED_KINDS, bcm.UNDETERMINED_KINDS)
    assert set().union(*sets) == kinds
    assert sum(len(x) for x in sets) == len(kinds)  # disjoint


def test_bc15_a_typed_line_is_not_volume_and_a_linked_export_refuses():
    # BC 18: a typed line reads its stated class; unset refuses (GK B2 BC 18 V4).
    assert bcm._volume_line(_line(volume_class="fixed")) is False
    with pytest.raises(VolumeFactorTypedLine):
        bcm._volume_line(_line())
    assert bcm._volume_line(_line(**_NH3)) is True
    cap = _line(**{**_NH3, "quantity_source": "linked:capacity.pv@1"})
    assert bcm._volume_line(cap) is False
    exp = _line(**{**_NH3, "quantity_source": "linked:export.grid@1"})
    with pytest.raises(VolumeFactorUnclassified) as e:
        bcm._volume_line(exp)
    assert e.value.field == "linked:export"


def test_bc15_a_difference_line_moves_both_legs_or_refuses():
    """A difference line ((price - ref) x q) nets to zero only in its money year: an
    undetermined one with a quantity refuses even at amount 0, and a scaled one scales
    its quantity with its amount."""
    cfd = TemplateLine(
        "cfd", "cfd_settlement", 0.0, "ppa", price=50.0, price_qty_mwh=100.0
    )
    with pytest.raises(VolumeFactorUnclassified):
        bcm._ic_scaled(cfd, 0.5)
    assert bcm._ic_scaled(dataclasses.replace(cfd, price_qty_mwh=0.0), 0.5) is not None
    bill = TemplateLine(
        "bill", "energy_import", -300.0, "tariff", price=3.0, price_qty_mwh=100.0
    )
    got = bcm._ic_scaled(bill, 0.25)
    assert (got.amount, got.price_qty_mwh, got.price) == (-75.0, 25.0, 3.0)
    assert bcm._ic_scaled(TemplateLine("f", "fom", -20.0, "opex"), 0.25).amount == -20.0


def test_bc15_v1_c3_the_display_keys_state_the_basis_and_the_ignored_years():
    disp = bcm.volume_factor_display
    assert disp(_lease_case(None), _OPS) == {}
    assert disp(_lease_case({y: 1.0 for y in _OPS}), _OPS) == {}
    got = disp(_lease_case({2031: 0.5, 2032: 1.0, 2040: 0.2, 2020: 1.0}), _OPS)
    assert got == {
        "volume_factor": {"2031": 0.5},
        "volume_factor_note": bcm.VOLUME_FACTOR_NOTE,
        "volume_factor_ignored": [2020, 2040],
    }
    assert "not re-solved" in bcm.VOLUME_FACTOR_NOTE


# ── Walk 03 case B: a capex line's life feeds the remaining-life terminal rule ──

RLA = {"method": "remaining_life_annuity"}
RULES = ["fixed", "part_lifetimes"]
REAL = 1.06 / 1.02 - 1.0  # the sizing's 6 % without the case's 2 % inflation


def _rla_ic(rule="fixed", rate=0.06):
    return dataclasses.replace(
        _ic(terminal_value=RLA, replacement_rule=rule),
        lp_basis=LpBasis(discount_rate=rate),
    )


def _crf(r, life):
    return r / (1.0 - (1.0 + r) ** -life)


def _apf(r, y):
    return 0.0 if y <= 0 else (1.0 - (1.0 + r) ** -y) / r


def _reasons(r):
    return [x for v in r.op.reasons.values() for x in v]


def _terms(r, name):
    return [t for t in r.op.terminal_terms if t.asset == name]


def _term(r, name):
    (t,) = _terms(r, name)
    return t


@pytest.mark.parametrize("rule", RULES)
def test_a_capex_line_is_valued_by_the_remaining_life_rule_over_its_life(rule):
    # The IPP repro: a typed capex line is a terminal term, never
    # `terminal_part_unknown:<line>:investment`, so NPV and IRR are established.
    _bc, r = _run(_inputs(_capex()), ic=_rla_ic(rule))
    assert not any("terminal_part_unknown" in x for x in _reasons(r))
    assert r.sections["operating"] == "ok"
    t = _term(r, "plant")
    # Bought at COD 2031, serves 10 y, the horizon is 2036: 5 y remain.
    assert (t.lifetime_years, t.start_year, t.remaining_years) == (10.0, 2031, 5.0)
    # In the last study year's prices (paid 2031, last year 2035), at the real rate (END-VALUE-1).
    assert t.base == pytest.approx(600.0 * 1.02**4)
    assert t.value == pytest.approx(t.base * _crf(REAL, 10) * _apf(REAL, 5))
    k = kpis(r, pnl(r))
    assert k["project_npv"].value is not None and k["project_irr"].value is not None


@pytest.mark.parametrize("rule", RULES)
def test_a_staged_capex_line_is_valued_from_its_stage_purchase(rule):
    _bc, r = _run(_inputs(_capex(start_year=2033)), ic=_rla_ic(rule))
    t = _term(r, "plant")
    ((_name, _cod, paid, amount),) = r.op.stage_items
    assert t.base == pytest.approx(amount * 1.02**3) and paid == 2032
    assert (t.start_year, t.remaining_years) == (2033, 7.0)
    assert t.value == pytest.approx(t.base * _crf(REAL, 10) * _apf(REAL, 7))


@pytest.mark.parametrize("rule", RULES)
def test_a_refreshed_capex_line_is_valued_from_the_refresh_the_case_pays(rule):
    # Both rules pay the refresh entries (the line is not governed), so the term
    # follows the last one: paid in 2035, it serves from 2036 for 10 y.
    _bc, r = _run(_inputs(_capex(refresh_years=2.0)), ic=_rla_ic(rule))
    t = _term(r, "plant")
    assert (t.start_year, t.remaining_years) == (2036, 10.0)
    paid = r.op.replacement[_at(r, 2035)]
    assert paid > 600.0 and t.base == pytest.approx(paid)
    assert t.value == pytest.approx(paid * _crf(REAL, 10) * _apf(REAL, 10))


def test_a_capex_line_whose_life_ends_inside_the_horizon_is_worth_nothing():
    _bc, r = _run(_inputs(_capex(life_years=3.0)), ic=_rla_ic())
    t = _term(r, "plant")
    assert t.remaining_years == -2.0 and t.value == 0.0
    assert not any("plant" in x for x in _reasons(r))


def test_a_capex_line_typed_at_zero_has_no_term_and_no_reason():
    _bc, r = _run(_inputs(_capex(price=0.0)), ic=_rla_ic())
    assert _terms(r, "plant") == [] and not any("plant" in x for x in _reasons(r))


@pytest.mark.parametrize("life", [0.5, math.inf])
def test_a_terminal_life_below_a_year_or_infinite_is_terminal_part_unknown(life):
    # The model refuses such a life (`LineItem.life_years`: Finite, ge=1.0); the
    # engine still floors it, never a crash.
    bc = build_business_case(_rla_ic(), _inputs(_capex()), {})
    assets = tuple(
        dataclasses.replace(a, terminal_lifetime_years=life) if a.name == "plant" else a
        for a in bc.case.assets
    )
    r = run_case(dataclasses.replace(bc.case, assets=assets), PACK)
    assert "terminal_part_unknown:plant:investment" in _reasons(r)


def test_a_terminal_life_on_a_composite_asset_is_refused():
    parts = (AssetPart("power", 1.0, 10.0), AssetPart("energy", 1.0, 15.0))
    with pytest.raises(ValueError, match="terminal_lifetime_years"):
        AssetFinance(
            "bess", "StorageUnit", 2.0, 15.0, parts=parts, terminal_lifetime_years=10.0
        )
    # Refused for the parts' count, even where no part lifetime replaces them.
    never = (AssetPart("a", 1.0, math.inf), AssetPart("b", 1.0, math.inf))
    with pytest.raises(ValueError, match="is for one part, not 2"):
        AssetFinance(
            "kit",
            "business_case",
            2.0,
            math.inf,
            parts=never,
            terminal_lifetime_years=9.0,
        )
    # One explicit part takes it only where no part lifetime replaces the asset.
    inf = AssetPart("investment", 1.0, math.inf)
    one = AssetFinance(
        "kit",
        "business_case",
        1.0,
        math.inf,
        parts=(inf,),
        terminal_lifetime_years=10.0,
    )
    assert one.terminal_lifetime_years == 10.0
    for life in (25.0, None):
        with pytest.raises(ValueError, match="needs an infinite lifetime"):
            AssetFinance("pv", "Generator", 1.0, life, terminal_lifetime_years=10.0)
    assert AssetFinance("bess", "StorageUnit", 2.0, 15.0, parts=parts).parts == parts


@pytest.mark.parametrize("rule", RULES)
def test_a_refreshed_capex_line_typed_at_zero_has_no_term_and_no_entry(rule):
    bc, r = _run(_inputs(_capex(price=0.0, refresh_years=2.0)), ic=_rla_ic(rule))
    assert not any(name == "plant" for _y, name, _x in bc.case.inputs.replacement_capex)
    assert _terms(r, "plant") == [] and not any("plant" in x for x in _reasons(r))


@pytest.mark.parametrize("rule", RULES)
def test_the_life_never_schedules_a_replacement_of_the_line(rule):
    # The life values the terminal only: a line is replaced by its refresh years,
    # under either rule, never repurchased at its life (no replacement_rule_conflict).
    bc, r = _run(_inputs(_capex(life_years=2.0, refresh_years=3.0)), ic=_rla_ic(rule))
    plant = bc.case.assets[-1]
    assert math.isinf(plant.lifetime_years) and plant.terminal_lifetime_years == 2.0
    assert [x.year for x, _v in r.op.replacement_items if x.asset == "plant"] == [2034]


def test_the_terminal_life_enters_the_digests_only_where_the_rule_reads_it():
    from services.results.finance_case import _canon

    # The IC case hash (`_canon`): an asset without a terminal-only life keeps its key out.
    ic = _rla_ic()
    bc = build_business_case(ic, _inputs(_capex()), {})
    assert "terminal_lifetime_years" not in json.dumps(_canon(ic))
    (plant,) = [a for a in _canon(bc.case)["assets"] if a["name"] == "plant"]
    assert plant["terminal_lifetime_years"] == 10.0
    # The BC digest, pinned to master before walk 03 case B: unchanged where the rule
    # does not read a capex line's life, changed (a stored report reads stale) where it does.
    assert (
        bcm.business_case_hash(ic, _inputs(_line()), {})
        == "806bb649435e0dc50bdbb0ebeba5341c"
    )
    assert (
        bcm.business_case_hash(_ic(), _inputs(_capex()), {})
        == "20735455cae9629c5d4532dcb3ede0b8"
    )
    assert bc.hash != "c1aad8d6e0ff781c03b54164a89de607"


def test_the_npv_without_end_value_stands_beside_the_npv():
    """END-VALUE-1: the KPI is the case's own NPV with no end value counted, and n/a where it counts none."""
    _bc, r = _run(_inputs(_capex()), ic=_rla_ic())
    _bc, bare = _run(
        _inputs(_capex()),
        ic=dataclasses.replace(_ic(), lp_basis=LpBasis(discount_rate=0.06)),
    )
    k, none = kpis(r, pnl(r)), kpis(bare, pnl(bare))
    assert none["project_npv_without_end_value"].reason == "no_end_value"
    assert k["project_npv_without_end_value"].value == pytest.approx(
        none["project_npv"].value
    )
    assert k["project_npv"].value > k["project_npv_without_end_value"].value


def test_an_npv_without_end_value_that_is_missing_says_why():
    ic = _rla_ic()
    unrated = ic.inputs.model_copy(update={"wacc_nominal": None})
    _bc, r = _run(_inputs(_capex()), ic=dataclasses.replace(ic, inputs=unrated))
    assert kpis(r, pnl(r))["project_npv_without_end_value"] == Kpi(
        None, "not_established", "wacc_nominal_missing", "USD"
    )
    bill = TemplateLine("bill", "energy_import", None, "tariff")
    _bc, r = _run(
        _inputs(_capex()),
        ic=dataclasses.replace(ic, templates=_ic(lines=(bill,)).templates),
    )
    k = kpis(r, pnl(r))
    assert k["project_npv_without_end_value"].status == "not_established"
    assert (
        k["project_npv_without_end_value"].reason
        == k["project_npv"].reason
        != "wacc_nominal_missing"
    )


# ── a contract line with its own yearly amounts (market plus premium, E5-08) ──


def _premium(**kw):
    return TemplateLine(
        "ppa",
        **{
            "stream": "ppa_settlement",
            "amount": 100.0,
            "esc_class": "contract",
            "indexation": 0.0,
            "amount_by_year": tuple((2031 + i, 100.0 + i) for i in range(30)),
            **kw,
        },
    )


def test_a_dropped_share_takes_its_part_of_every_yearly_amount():
    left = bcm._dropped(_premium(), 0.25)
    assert left.amount == 75.0
    assert dict(left.amount_by_year)[2040] == pytest.approx(0.75 * 109.0)


def test_a_yearly_amount_that_overflows_is_not_established():
    out = bcm._scaled_line(_premium(amount_by_year=((2031, 1e308),)), 10.0)
    assert out.amount is None and out.amount_by_year == ()


def test_a_line_that_nets_to_zero_in_the_modelled_year_is_not_a_zero_row():
    line = _premium(amount=0.0)
    with pytest.raises(VolumeFactorUnclassified):
        bcm._ic_scaled(line, 0.6)
    nothing = _premium(amount=0.0, amount_by_year=())
    assert bcm._ic_scaled(nothing, 0.6) is nothing


def test_a_premium_line_prices_its_volume_even_when_it_nets_to_zero(monkeypatch):
    seen = []
    monkeypatch.setattr(bcm, "ledger_clash", lambda _id, valued: seen.append(valued))
    line = _line(name="linked", quantity=None, quantity_source="linked:served@main")
    ic = _ic(lines=(_premium(amount=0.0),))
    bcm._refuse_clashes(ic, _inputs(line), {"linked": 1.0})
    assert seen == [{"ppa_settlement"}]
