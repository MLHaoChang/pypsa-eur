"""
IC G2 (plan `docs/superpowers/plans/2026-10-07-ic-g1-g2-campus-equipment.md` §4 WP-G2; G-4 … G-11): campus-chosen
equipment as owner capex in the same investment case, `build_finance_case(..., extra_assets=())`.

- G-4. `ExtraOwnerAsset(name, kind, basis, quantity, parts, build_year, source, source_hash)` validates itself
  (`extra_asset_invalid:<name>:<field>`); its parts are read by attribute (an `asset_schema` `UpfrontPart` as is)
  and `services.finance` never loads the solve stack.
- G-5. Each extra asset is one `AssetFinance` after the network assets: `campus:<kind>`, no carrier, overnight =
  Σ upfront per unit × quantity; excluded from incentives (flagged); its tax class from
  `depreciation_class_by_asset`; the replacement and terminal-value rules apply.
- G-6. Its fixed O&M is one `extra_asset_fom:<name>` template line per period, unscaled, never in the
  counterfactual. G-7. COD by year against the case COD. G-8. Never in the counterfactual.
- G-9. Refusals and the may-double-count flag. G-10. The report block, the xlsx rows and the hash.

The site (`test_finance_case_storage_and_meters._site`): 1 MW load, 2 MW PV (800 k/MW, 25 y), a 1 MW / 2 h
BESS (600 k, 15 y), one representative day weighted to a year. The extras: a 132/33 kV 40 MVA transformer
(1.8 MEUR, 40 y, FOM 1.5 %), 2.5 km of a 33 kV cable (90 kEUR/km, 40 y, FOM 0.5 %), a 5 Mvar capacitor bank
(90 kEUR, 25 y, FOM 2 %) and a 5 Mvar STATCOM (450 kEUR, 20 y, FOM 3 %), the defaults pack's campus rows.
"""
from __future__ import annotations

import copy
import dataclasses
import io
from datetime import date

import pytest

from models.finance import ESCALATION_CLASSES, FinanceInputs
from services.finance.case import FinanceRefused
from tests.test_campus_electrical_service import hub, user_and_db  # noqa: F401  (fixtures)

COD = date(2030, 1, 1)
HASH = "0123456789abcdef"


def _part(per_unit, life, fom, *, derived=False):
    from services.asset_schema.access import UpfrontPart

    return UpfrontPart("investment", per_unit, life, fom, derived_from_capital_cost=derived)


def _ext(name="trf", kind="transformer", basis="lump", quantity=1, parts=None, build_year=2030,
         source="campus study s1", source_hash=HASH):
    from services.finance.case import ExtraOwnerAsset

    return ExtraOwnerAsset(name=name, kind=kind, basis=basis, quantity=quantity,
                           parts=parts if parts is not None else (_part(1_800_000.0, 40.0, 0.015),),
                           build_year=build_year, source=source, source_hash=source_hash)


TRF = dict(name="trf", kind="transformer", basis="lump", quantity=1)
CABLE = dict(name="feeder_cable", kind="cable", basis="per_km", quantity=2.5,
             parts="cable")
CAP = dict(name="cap", kind="capacitor_bank", basis="lump", quantity=1, parts="cap")
STATCOM = dict(name="sc", kind="statcom", basis="lump", quantity=1, parts="statcom")
PARTS = {"cable": (90_000.0, 40.0, 0.005), "cap": (90_000.0, 25.0, 0.02),
         "statcom": (450_000.0, 20.0, 0.03)}


def _mk(spec, **over):
    kw = dict(spec, **over)
    if isinstance(kw.get("parts"), str):
        kw["parts"] = (_part(*PARTS[kw["parts"]]),)
    return _ext(**kw)


def _fin(**over) -> FinanceInputs:
    kw = dict(financial_close=date(2029, 1, 1), cod_by_asset={"pv": COD, "bess": COD},
              analysis_years=15, contingency_share=0.0,
              escalation={c: 0.02 for c in ESCALATION_CLASSES},
              degradation_by_asset={"pv": 0.0, "bess": 0.0}, tax_losses="offset_other_income",
              financing_fee_tax="not_deducted", wacc_nominal=0.07, cost_of_equity=0.10,
              inflation=0.02)
    kw.update(over)
    return FinanceInputs(**kw)


def _build(n, cfg, fin=None, extras=(), **kw):
    import routers.results as R
    from services.results.finance_case import build_finance_case

    return build_finance_case(n, cfg, fin or _fin(), result_df=R._result_df,
                              extra_assets=tuple(extras), **kw)


def _refused(*a, **kw) -> FinanceRefused:
    with pytest.raises(FinanceRefused) as exc:
        _build(*a, **kw)
    return exc.value


@pytest.fixture
def solved(reset_backend):
    from tests.test_finance_case_storage_and_meters import _commercial, _single_owner, _site
    from tests.test_value_flow_reconciliation import _solve

    n = _site()
    return _solve(n, _commercial(_single_owner(n)))


def _lines(t) -> dict:
    return {ln.key: ln for ln in t.lines}


# ── G-4: the record validates itself; no solve stack ─────────────────────────


@pytest.mark.parametrize("over,field", [
    ({"name": ""}, "name"),
    ({"kind": "busbar"}, "kind"),
    ({"basis": "per_MW"}, "basis"),
    ({"quantity": 0}, "quantity"),
    ({"quantity": float("inf")}, "quantity"),
    ({"quantity": float("nan")}, "quantity"),
    ({"quantity": 1.5}, "quantity"),                                    # lump: whole units
    ({"basis": "per_bay", "kind": "switchgear", "quantity": 2.5}, "quantity"),
    ({"parts": ()}, "parts"),
    ({"build_year": 1899}, "build_year"),
    ({"build_year": 2201}, "build_year"),
    ({"source_hash": "abc"}, "source_hash"),
    ({"source_hash": "0123456789abcdeg"}, "source_hash"),
    ({"parts": ("lifetime", None)}, "lifetime"),
    ({"parts": ("lifetime", float("nan"))}, "lifetime"),
    ({"parts": ("lifetime", float("inf"))}, "lifetime"),
    ({"parts": ("lifetime", 0.5)}, "lifetime"),
    ({"parts": ("upfront_per_unit", -1.0)}, "upfront_per_unit"),
    ({"parts": ("upfront_per_unit", float("inf"))}, "upfront_per_unit"),
    ({"parts": ("fom_share", 1.5)}, "fom_share"),
    ({"parts": ("fom_share", None)}, "fom_share"),
])
def test_an_invalid_extra_asset_names_its_field(over, field):
    if isinstance(over.get("parts"), tuple) and over["parts"] and isinstance(over["parts"][0], str):
        attr, v = over["parts"]
        p = {"per_unit": 1_800_000.0, "life": 40.0, "fom": 0.015}
        p[{"lifetime": "life", "upfront_per_unit": "per_unit", "fom_share": "fom"}[attr]] = v
        over = {"parts": (_part(p["per_unit"], p["life"], p["fom"]),)}
    name = over.get("name", "trf")
    with pytest.raises(ValueError, match=f"extra_asset_invalid:{name}:{field}"):
        _ext(**over)


def test_a_cable_takes_fractional_km_and_a_real_upfront_part_is_accepted():
    from services.finance.case import ExtraAssetPart

    e = _mk(CABLE)
    # A real `asset_schema` UpfrontPart is read by attribute and normalised (G2 r2 note 2).
    assert e.quantity == 2.5
    assert e.parts == (ExtraAssetPart("investment", 90_000.0, 40.0, 0.005, False),)


def test_the_approved_campus_name_with_a_colon_is_accepted():
    """§8's name `campus:<library_id>#<k>` (gate r1 note 1: the ':' refusal is reverted)."""
    e = _ext(name="campus:TR_132_33_40#1")
    assert e.name == "campus:TR_132_33_40#1"
    assert e.asset_finance().name == "campus:TR_132_33_40#1"


def test_mapping_parts_in_a_list_are_normalised_to_frozen_finance_parts():
    """The campus producer writes parts as a list of dicts (`extra_owner_assets`): accepted and
    normalised to a tuple of `ExtraAssetPart` (a frozen dataclass, so the hash reads fields)."""
    import dataclasses as dc

    from services.finance.case import ExtraAssetPart

    e = _ext(parts=[{"name": "investment", "upfront_per_unit": 1_800_000.0, "lifetime": 40.0,
                     "fom_share": 0.015}])
    assert isinstance(e.parts, tuple)
    assert e.parts == (ExtraAssetPart("investment", 1_800_000.0, 40.0, 0.015, False),)
    assert dc.is_dataclass(e.parts[0]) and dc.fields(ExtraAssetPart)[-1].name == \
        "derived_from_capital_cost"
    with pytest.raises(dc.FrozenInstanceError):
        e.parts[0].lifetime = 1.0
    d = _ext(parts=({"name": "investment", "upfront_per_unit": 1.0, "lifetime": 40.0,
                     "fom_share": 0.0, "derived_from_capital_cost": True},))
    assert d.parts[0].derived_from_capital_cost is True
    # A mapping missing a key, or one with a value check failing, is refused as before.
    with pytest.raises(ValueError, match="extra_asset_invalid:trf:parts"):
        _ext(parts=[{"name": "investment", "upfront_per_unit": 1.0, "lifetime": 40.0}])
    with pytest.raises(ValueError, match="extra_asset_invalid:trf:lifetime"):
        _ext(parts=[{"name": "investment", "upfront_per_unit": 1.0, "lifetime": 0.5,
                     "fom_share": 0.0}])
    with pytest.raises(ValueError, match="extra_asset_invalid:trf:parts"):
        _ext(parts="investment")


def test_a_part_that_is_not_a_dataclass_or_misses_a_field_is_invalid():
    import types
    from dataclasses import dataclass

    ns = types.SimpleNamespace(name="investment", upfront_per_unit=1.0, lifetime=40.0, fom_share=0.0,
                               derived_from_capital_cost=False)

    @dataclass(frozen=True)
    class NoFom:
        name: str
        upfront_per_unit: float
        lifetime: float

    for bad in (ns, NoFom("investment", 1.0, 40.0), ("investment", 1.0, 40.0, 0.0)):
        with pytest.raises(ValueError, match="extra_asset_invalid:trf:parts"):
            _ext(parts=(bad,))


# ── IC G3 F-1: validated, then stored as float; a strict flag; a named part ──


def _mapping_part(**over):
    return {"name": "investment", "upfront_per_unit": 1_800_000.0, "lifetime": 40.0,
            "fom_share": 0.015, **over}


def test_an_int_and_a_float_of_the_same_value_are_stored_and_hashed_alike():
    from services.results.finance_case import finance_case_hash

    ints = _ext(quantity=2, parts=[_mapping_part(upfront_per_unit=1_800_000, lifetime=40,
                                                 fom_share=0)])
    floats = _ext(quantity=2.0, parts=[_mapping_part(fom_share=0.0)])
    assert ints == floats
    assert type(ints.quantity) is float
    assert all(type(getattr(ints.parts[0], f)) is float
               for f in ("upfront_per_unit", "lifetime", "fom_share"))
    assert finance_case_hash(_hash_fixture(extra_assets=(ints,))) == \
        finance_case_hash(_hash_fixture(extra_assets=(floats,)))


@pytest.mark.parametrize("field,value", [
    ("quantity", True), ("quantity", "5"),
    ("upfront_per_unit", True), ("upfront_per_unit", "5"),
    ("lifetime", True), ("lifetime", "40"),
    ("fom_share", False), ("fom_share", "0.1"),
])
def test_a_bool_or_a_string_is_still_refused_before_any_cast(field, value):
    if field == "quantity":
        with pytest.raises(ValueError, match="extra_asset_invalid:trf:quantity"):
            _ext(quantity=value)
    else:
        with pytest.raises(ValueError, match=f"extra_asset_invalid:trf:{field}"):
            _ext(parts=[_mapping_part(**{field: value})])


def test_derived_from_capital_cost_must_be_a_real_bool():
    import numpy as np

    for bad in ("false", "True", 0, 1, None):
        with pytest.raises(ValueError, match="extra_asset_invalid:trf:derived_from_capital_cost"):
            _ext(parts=[_mapping_part(derived_from_capital_cost=bad)])
    got = _ext(parts=[_mapping_part(derived_from_capital_cost=np.bool_(True))])
    # Stored as a Python bool: a `numpy.bool_` would hash as the string "True".
    assert got.parts[0].derived_from_capital_cost is True
    assert _ext(parts=[_mapping_part()]).parts[0].derived_from_capital_cost is False


@pytest.mark.parametrize("name", ["", "   ", None, 7])
def test_a_part_needs_a_non_empty_string_name(name):
    with pytest.raises(ValueError, match="extra_asset_invalid:trf:parts"):
        _ext(parts=[_mapping_part(name=name)])


def test_importing_the_finance_case_never_loads_the_solve_stack_or_asset_schema():
    import subprocess
    import sys
    from pathlib import Path

    code = ("import sys, services.finance.case, services.finance.engine\n"
            "bad = sorted(m for m in sys.modules if m.startswith(('services.solver', "
            "'services.asset_schema', 'services.results', 'routers')))\n"
            "print(','.join(bad))\n")
    res = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[1],
                         capture_output=True, text=True, timeout=120)
    assert res.returncode == 0, res.stderr[-2000:]
    assert res.stdout.strip() == ""


# ── G-5, G-6, G-8: into the case ─────────────────────────────────────────────


@pytest.mark.live_solve
def test_extra_assets_are_owner_capex_with_their_fom_and_no_counterfactual(solved):
    from services.finance.engine import run_case

    n, cfg = solved
    base = _build(n, cfg)
    case = _build(n, cfg, extras=(_ext(), _mk(CABLE)))
    names = [a.name for a in case.assets]
    assert names == [a.name for a in base.assets] + ["trf", "feeder_cable"]
    trf, cable = case.assets[-2:]
    assert (trf.component, trf.carrier, trf.lifetime_years) == ("campus:transformer", None, 40.0)
    assert trf.overnight_cost == pytest.approx(1_800_000.0)
    assert (cable.component, cable.carrier) == ("campus:cable", None)
    assert cable.overnight_cost == pytest.approx(2.5 * 90_000.0)
    assert [(p.name, p.overnight_cost, p.lifetime_years, p.fom_share) for p in cable.parts] == \
        [("investment", pytest.approx(225_000.0), 40.0, 0.005)]
    assert case.extra_assets[0].name == "trf" and base.extra_assets == ()
    assert "cod_from_build_year:trf" in case.flags
    # G-8: the counterfactual is the same with and without extras.
    assert case.counterfactual == base.counterfactual
    assert case.counterfactual_hash == base.counterfactual_hash
    # G-6: one FOM line per extra and template, −fom_share × overnight, opex, base-year money.
    (t,) = case.templates
    fom = _lines(t)["extra_asset_fom:trf"]
    assert (fom.stream, fom.esc_class, fom.source, fom.source_id, fom.money_year) == \
        ("fom", "opex", "extra_asset_fom", "trf", case.base_year)
    assert fom.amount == pytest.approx(-0.015 * 1_800_000.0)
    assert _lines(t)["extra_asset_fom:feeder_cable"].amount == pytest.approx(-0.005 * 225_000.0)
    assert not any(k.startswith("extra_asset_fom") for cf in case.counterfactual for k in _lines(cf))
    # Capex: the project capex includes them, × (1 + contingency).
    r0 = run_case(dataclasses.replace(base, inputs=_fin(contingency_share=0.1)))
    r = run_case(dataclasses.replace(case, inputs=_fin(contingency_share=0.1)))
    assert float(r.op.capex.sum()) == pytest.approx(float(r0.op.capex.sum())
                                                    + 1.1 * (1_800_000.0 + 225_000.0) / 1.02)  # paid in 2029 (E5-24)
    tl = r.tl
    for y in (2030, 2035, 2044):
        assert r.op.lines["extra_asset_fom:trf"][tl.index(y)] == \
            pytest.approx(-27_000.0 * 1.02 ** (y - case.base_year))


@pytest.mark.live_solve
def test_replacements_and_the_terminal_value_include_the_extra_parts(solved):
    """A 25-y capacitor bank on a 30-y axis from COD 2030: re-bought in 2054 (its last service year),
    that purchase serves 2055–2079, 20 years past the horizon 2060."""
    from services.finance.engine import run_case
    from services.finance.report import assemble_finance_sections

    n, cfg = solved
    fin = _fin(analysis_years=30, replacement_rule="part_lifetimes",
               terminal_value={"method": "remaining_life_annuity"})
    case = _build(n, cfg, fin, extras=(_mk(CAP),))
    r = run_case(case)
    cap_items = [(x.year, x.part, v) for x, v in r.op.replacement_items if x.asset == "cap"]
    assert cap_items == [(2054, "investment", pytest.approx(90_000.0 * 1.02 ** 24))]
    (term,) = [t for t in r.op.terminal_terms if t.asset == "cap"]
    rate = (1 + case.lp_basis.discount_rate) / 1.02 - 1  # real, as the sizing's
    crf = rate / (1 - (1 + rate) ** -25)
    apf = (1 - (1 + rate) ** -20) / rate
    assert (term.start_year, term.remaining_years, term.asset_rate) == (2055, 20.0, pytest.approx(rate))
    assert term.value == pytest.approx(90_000.0 * 1.02 ** 29 * crf * apf, rel=1e-12)
    rep = assemble_finance_sections(r, case)
    lines = [ln for ln in rep.cashflow_lines if ln.provenance.source_id == "cap:investment"]
    assert [ln.year for ln in lines] == [2054]
    tv = rep.sections["project"].payload["terminal_value"]
    assert "cap" in {t["asset"] for t in tv["terms"]}
    assert "never charged by the LP" in tv["rate_basis"]


@pytest.mark.live_solve
def test_under_fixed_a_short_extra_needs_a_replacement_entry(solved):
    from services.finance.engine import run_case

    n, cfg = solved
    fin = _fin(analysis_years=25, replacement_capex=[(2044, "bess", 600_000.0)])
    case = _build(n, cfg, fin, extras=(_mk(STATCOM),))
    with pytest.raises(FinanceRefused) as exc:
        run_case(case)
    assert exc.value.code == "asset_lifetime_short" and "sc" in exc.value.detail
    ok = dataclasses.replace(case, inputs=_fin(analysis_years=25, replacement_capex=[
        (2044, "bess", 600_000.0), (2049, "sc", 450_000.0)]))
    assert run_case(ok).op.status["capex"] == "ok"


# ── G-7: COD by year ─────────────────────────────────────────────────────────


@pytest.mark.live_solve
def test_an_extra_asset_cod_is_compared_by_year(solved):
    n, cfg = solved
    cod = date(2027, 7, 1)
    fin = _fin(financial_close=date(2027, 1, 1), cod_by_asset={"pv": cod, "bess": cod})
    case = _build(n, cfg, fin, extras=(_ext(build_year=2027),))
    assert case.cod == cod and "cod_from_build_year:trf" in case.flags
    assert _refused(n, cfg, fin, extras=(_ext(build_year=2026),)).code == "cod_mismatch"
    # A later build year is a stage (P5c), but this network has one period:
    # no period for the stage to start in (was `extra_asset_staged_build:trf`).
    assert _refused(n, cfg, fin, extras=(_ext(build_year=2028),)).code == \
        "staged_cod_not_active_period:trf"
    typed = _fin(financial_close=date(2027, 1, 1),
                 cod_by_asset={"pv": cod, "bess": cod, "trf": date(2027, 1, 1)})
    assert _refused(n, cfg, typed, extras=(_ext(build_year=2027),)).code == "cod_mismatch"
    same = _fin(financial_close=date(2027, 1, 1), cod_by_asset={"pv": cod, "bess": cod, "trf": cod})
    got = _build(n, cfg, same, extras=(_ext(build_year=2028),))      # a typed entry wins
    assert got.cod == cod and "cod_from_build_year:trf" not in got.flags


# ── G-6 on a two-period network with an annualised template ─────────────────


@pytest.mark.live_solve
def test_the_fom_line_is_unscaled_once_per_period_and_never_in_the_counterfactual(reset_backend):
    from tests.test_finance_case_adapter import OWNED, _fin as adapter_fin
    from tests.test_value_flow_reconciliation import _commercial, _network, _solve

    n, cfg = _solve(_network(multi=True), _commercial(OWNED), multi=True)
    case = _build(n, cfg, adapter_fin(annualise=True), extras=(_ext(),))
    assert any(f.startswith("template_annualised:") for f in case.flags)
    assert [t.first_year for t in case.templates] == [2030, 2040]
    for t, period in zip(case.templates, ("2030", "2040")):
        got = [ln for ln in t.lines if ln.key == "extra_asset_fom:trf"]
        assert len(got) == 1
        assert got[0].amount == pytest.approx(-27_000.0)            # not × 8760 / 168
        assert (got[0].period, got[0].money_year) == (period, 2030)
    assert not any(ln.key.startswith("extra_asset_fom") for t in case.counterfactual
                   for ln in t.lines)


# ── G-5: incentives and tax ──────────────────────────────────────────────────


@pytest.mark.live_solve
@pytest.mark.parametrize("classes", [["battery"], []], ids=["asset_classes", "all_assets"])
def test_incentives_exclude_the_extra_assets(solved, classes):
    from services.finance.engine import run_case

    n, cfg = solved
    grant = {"kind": "grant", "rate": 0.3, "grant_tax_treatment": "taxable",
             "eligibility": {"asset_classes": classes}}
    fin = _fin(incentives=[grant])
    base = run_case(_build(n, cfg, fin))
    r = run_case(_build(n, cfg, fin, extras=(_ext(),)))
    assert r.incentives.established(), r.incentives.reasons
    assert "incentive_excludes_extra_asset:trf" in r.flags
    assert [ln.assets for ln in r.incentives.lines] == [ln.assets for ln in base.incentives.lines]
    assert "trf" not in r.incentives.lines[0].assets
    assert float(r.incentives.grant.sum()) == pytest.approx(float(base.incentives.grant.sum()))


@pytest.mark.live_solve
def test_an_extra_asset_tax_class_comes_from_the_inputs(solved):
    from services.finance.engine import run_case
    from services.finance.packs.base import load_pack

    n, cfg = solved
    pack = load_pack("eu_de", as_of=date(2026, 6, 1))
    common = dict(hebesatz_pct=400.0, acquisition_date=date(2029, 6, 1))
    missing = run_case(_build(n, cfg, _fin(**common, depreciation_class_by_asset={
        "pv": "afa_20", "bess": "afa_10"}), extras=(_ext(kind="shunt_reactor"),)), pack)
    assert "tax_input_missing:depreciation_class:trf: the German table has no line for it" in missing.reasons["tax"]
    # A transformer has a default life in the German pack (CAMPUS-DEPR-1), and the case says so.
    default = run_case(_build(n, cfg, _fin(**common, depreciation_class_by_asset={
        "pv": "afa_20", "bess": "afa_10"}), extras=(_ext(),)), pack)
    assert default.tax is not None and "depreciation_class_assumed:trf:20" in default.flags
    stated = run_case(_build(n, cfg, _fin(**common, depreciation_class_by_asset={
        "pv": "afa_20", "bess": "afa_10", "trf": "afa_20"}), extras=(_ext(),)), pack)
    assert not any("depreciation_class:trf" in x for x in stated.reasons.get("tax", []))
    assert stated.tax is not None, stated.reasons
    assert all(float(d.sum()) > 0 for d in stated.tax.depreciation.values())


# ── G-9: refusals and the double-count flag ──────────────────────────────────


@pytest.mark.live_solve
def test_the_adapter_refusals(solved):
    n, cfg = solved
    derived = _ext(parts=(_part(1_800_000.0, 40.0, 0.015, derived=True),))
    assert _refused(n, cfg, extras=(derived,)).code == "extra_asset_derived_upfront:trf"
    assert _refused(n, cfg, extras=(_ext(), _ext())).code == "extra_asset_duplicate:trf"
    assert _refused(n, cfg, extras=(_ext(name="bess"),)).code == \
        "extra_asset_duplicates_network_asset:bess"


@pytest.mark.live_solve
def test_a_transformer_or_cable_beside_an_owned_network_line_may_double_count(reset_backend):
    from tests.test_finance_case_storage_and_meters import _commercial, _single_owner, _site
    from tests.test_value_flow_reconciliation import _solve

    n = _site()
    n.add("Bus", "mv", carrier="AC")
    n.add("Line", "feeder", bus0="site", bus1="mv", s_nom=10.0, x=0.01, r=0.001)
    vf = _single_owner(n)
    vf = copy.deepcopy(vf)
    vf["asset_owners"].append({"asset_id": "feeder", "component": "Line", "owner": "site"})
    n, cfg = _solve(n, _commercial(vf))
    fin = _fin(cod_by_asset={"pv": COD, "bess": COD, "feeder": COD})
    case = _build(n, cfg, fin, extras=(_ext(), _mk(CABLE), _mk(CAP)))
    assert "feeder" in {a.name for a in case.assets}
    assert {"extra_asset_may_double_count:trf", "extra_asset_may_double_count:feeder_cable"} <= \
        set(case.flags)
    assert "extra_asset_may_double_count:cap" not in case.flags
    plain = _build(*_solve(_site(), _commercial(_single_owner(_site()))), extras=(_ext(),))
    assert not any(f.startswith("extra_asset_may_double_count") for f in plain.flags)


def _drawn(components, extras, cost=100_000.0):
    """The case of :func:`drawn_network` with these study assets."""
    n, cfg = drawn_network(components, cost)
    return _build(n, cfg, _fin(cod_by_asset={"pv": COD, "bess": COD, "T: 1": COD}), extras=extras)


def drawn_network(components, cost=100_000.0):
    """Solved: the site's 10 MW transformer in the network, once per component, at ``cost`` EUR/MW."""
    from tests.test_finance_case_storage_and_meters import _commercial, _single_owner, _site
    from tests.test_value_flow_reconciliation import _solve

    n = _site()
    n.add("Bus", "it", carrier="AC", v_nom=11.0)
    n.buses.loc["site", "v_nom"] = 33.0
    for c in components:
        money = dict(overnight_cost=cost if c == components[0] else 0.0, lifetime=40.0, discount_rate=0.07)
        if c == "Link":
            n.add("Link", "T: 1", bus0="site", bus1="it", p_nom=10.0, carrier="AC", **money)
        else:
            n.add("Transformer", "T: 1", bus0="site", bus1="it", s_nom=10.0, x=0.1, r=0.01, **money)
    vf = copy.deepcopy(_single_owner(n))
    vf["asset_owners"] = [o for o in vf["asset_owners"] if o["asset_id"] != "T: 1"]
    vf["asset_owners"] += [{"asset_id": "T: 1", "component": c, "owner": "site"} for c in components]
    return _solve(n, _commercial(vf))


def _twice(case):
    return [f for f in case.flags if f.startswith(("extra_asset_may_double_count", "extra_asset_same_as"))]


@pytest.mark.live_solve
def test_a_study_transformer_names_the_costed_element_it_was_drawn_from(reset_backend):
    """E6-13: the study draws its transformers from Links, which no warning looked at."""
    drawn = dataclasses.replace(_ext(name="campus:TR#1"), stands_for=("T: 1",))
    said = ["extra_asset_same_as_network_asset:campus:TR#1:T: 1"]
    assert _twice(_drawn(["Link"], (drawn,))) == said
    assert _twice(_drawn(["Transformer"], (drawn,))) == said
    # both costs stay in the case until the user says which one counts
    case = _drawn(["Link"], (drawn,))
    assert {a.name: a.overnight_cost for a in case.assets if a.name in ("T: 1", "campus:TR#1")} == \
        {"T: 1": 1_000_000.0, "campus:TR#1": 1_800_000.0}
    # nothing to warn of: no cost on it, or a study asset drawn from something else
    assert _twice(_drawn(["Link"], (drawn,), cost=0.0)) == []
    assert _twice(_drawn(["Link"], (dataclasses.replace(drawn, stands_for=("other",)),))) == []


def test_the_element_is_matched_by_its_component_too():
    """A Link and a Transformer may share a name: the study's comes from the Link."""
    import pypsa
    from services.finance.case import AssetFinance
    from services.results.finance_case import _drawn_twice

    n = pypsa.Network()
    n.add("Bus", ["a", "b"])
    n.add("Link", ["T1", "T2"], bus0="a", bus1="b")
    n.add("Transformer", "T1", bus0="a", bus1="b", x=0.1, s_nom=1.0)
    n.add("Line", "L1", bus0="a", bus1="b", x=0.1)
    trf = dataclasses.replace(_ext(), stands_for=("T1", "T2"))
    line = dataclasses.replace(_ext(name="cab", kind="cable"), stands_for=("L1",))
    paid = lambda *of: [AssetFinance(name=x, component=c, overnight_cost=5.0) for c, x in of]  # noqa: E731
    assert _drawn_twice(n, (trf,), paid(("Transformer", "T1"))) == {}
    assert _drawn_twice(n, (trf, line), paid(("Link", "T1"), ("Link", "T2"), ("Line", "L1"))) == \
        {"trf": ["T1", "T2"], "cab": ["L1"]}
    n.add("Link", "L1", bus0="a", bus1="b")                      # a cable is drawn from a Line or from a Link
    assert _drawn_twice(n, (line,), paid(("Link", "L1"))) == {"cab": ["L1"]}


def test_an_asset_that_names_no_element_keeps_its_hash_and_a_bad_name_is_refused():
    assert _ext().stands_for == ()
    with pytest.raises(ValueError, match="stands_for"):
        dataclasses.replace(_ext(), stands_for=["T1"])


# ── G-10: report, workbook and hash ──────────────────────────────────────────


def _hash_fixture(**over):
    """A hand case whose hash is pinned to its value on master 546f2cb (before G2)."""
    from services.finance.case import (
        AssetFinance, AssetPart, FinanceCase, LpBasis, Template, TemplateLine,
    )

    kw = dict(
        inputs=FinanceInputs(financial_close=date(2029, 1, 1), analysis_years=10,
                             contingency_share=0.0,
                             escalation={"tariff": 0.02, "opex": 0.02, "capex": 0.0}),
        owner="site", base_year=2030, cod=date(2030, 1, 1),
        templates=(Template(2030, (TemplateLine("bill", "energy_import", -1000.0, "tariff"),),
                            money_year=2030),),
        assets=(AssetFinance("bess", "StorageUnit", 1_600_000.0, 15.0, "battery",
                             (AssetPart("power", 400_000.0, 10.0, 0.01),
                              AssetPart("energy", 1_200_000.0, 15.0, None))),),
        flags=("cod_from_build_year:bess",), lp_basis=LpBasis(discount_rate=0.07))
    kw.update(over)
    return FinanceCase(**kw)


def test_a_case_without_extras_keeps_its_master_hash_and_extras_enter_the_hash():
    from services.results.finance_case import finance_case_hash

    assert finance_case_hash(_hash_fixture()) == "64e7a34307ea1af3"        # master 546f2cb
    with_one = finance_case_hash(_hash_fixture(extra_assets=(_ext(),)))
    assert with_one != "64e7a34307ea1af3"
    assert with_one == "03e09dc020aa2c04"        # master 6e1e677, before an asset could name a network element (E6-13)
    named = dataclasses.replace(_ext(), stands_for=("T1",))
    assert finance_case_hash(_hash_fixture(extra_assets=(named,))) != with_one
    other = finance_case_hash(_hash_fixture(extra_assets=(_ext(source_hash="fedcba9876543210"),)))
    assert other != with_one
    more = finance_case_hash(_hash_fixture(extra_assets=(_ext(quantity=2),)))
    assert more not in (with_one, other)


def test_a_case_without_a_campus_summary_keeps_its_master_hash():
    """campus-IC 02/05 (GK plan condition 4), beside the S0b and P5 omissions in
    `_canon`: `campus=None` is left out of the hash; a summary enters it."""
    from services.finance.case import CampusSummary
    from services.results.finance_case import _canon, finance_case_hash

    plain = _hash_fixture(campus=None)
    assert "campus" not in _canon(plain)
    assert finance_case_hash(plain) == "64e7a34307ea1af3"                  # master 546f2cb
    summary = CampusSummary("least_cost", (("campus:x#1", "assumed", True),), ())
    assert finance_case_hash(_hash_fixture(campus=summary)) != "64e7a34307ea1af3"


def test_a_summary_without_a_marked_need_keeps_its_master_hash():
    """`demand_only == ()` is left out of the hash, so every stored case with a campus summary stays current;
    a need the study marks as "for demand sites only" enters it."""
    from services.finance.case import CampusSummary
    from services.results.finance_case import _canon, finance_case_hash

    need = ("reactive", "no library combination")
    plain = CampusSummary("least_cost", (("campus:x#1", "assumed", True),), (need,))
    assert "demand_only" not in _canon(plain)
    assert finance_case_hash(_hash_fixture(campus=plain)) == "1ed678b9a380e244"        # master cf449f89
    marked = dataclasses.replace(plain, demand_only=(need,))
    assert _canon(marked)["demand_only"] == [list(need)] or _canon(marked)["demand_only"] == (need,)
    assert finance_case_hash(_hash_fixture(campus=marked)) != "1ed678b9a380e244"


@pytest.mark.live_solve
def test_the_report_block_reads_the_case_assets_and_the_workbook_lists_them(solved):
    from openpyxl import load_workbook

    from services.finance.case import scale_capex
    from services.finance.engine import run_case
    from services.finance.export_xlsx import build_workbook
    from services.finance.report import assemble_finance_sections

    n, cfg = solved
    case = scale_capex(_build(n, cfg, _fin(currency_year=2026), extras=(_ext(), _mk(CABLE))), 1.1)
    rep = assemble_finance_sections(run_case(case), case)
    block = rep.sections["project"].payload["extra_assets"]
    by = {b["name"]: b for b in block}
    assert set(by) == {"trf", "feeder_cable"}
    trf = by["trf"]
    assert (trf["kind"], trf["basis"], trf["quantity"], trf["build_year"], trf["source"],
            trf["source_hash"]) == ("transformer", "lump", 1, 2030, "campus study s1", HASH)
    assert trf["overnight_cost"] == pytest.approx(1.1 * 1_800_000.0)      # scale_capex reflected
    assert trf["parts"] == [{"name": "investment", "upfront_per_unit_as_passed": 1_800_000.0,
                             "overnight_cost": pytest.approx(1.1 * 1_800_000.0),
                             "lifetime": 40.0, "fom_share": 0.015}]
    assert "within its build year 2030" in trf["cod"]
    # base year 2030, price data 2026: read as real 2030 EUR (the money-year convention)
    assert "real 2030 EUR (2026 price data)" in trf["money_year"]
    # IC G3 gate C3: the case does not convert, and the route refuses another money year.
    assert "converted" not in trf["money_year"] and "refuses" in trf["money_year"]
    assert by["feeder_cable"]["overnight_cost"] == pytest.approx(1.1 * 225_000.0)
    ws = load_workbook(io.BytesIO(build_workbook(rep)))["About"]
    rows = [(ws.cell(i, 1).value, ws.cell(i, 2).value) for i in range(1, ws.max_row + 1)]
    extra = [v for k, v in rows if k == "Extra asset"]
    assert len(extra) == 2 and any("trf" in v and HASH in v for v in extra)
    # A case without extras carries an empty block (readers use .get on old payloads).
    plain = _build(n, cfg)
    assert assemble_finance_sections(run_case(plain), plain).sections["project"].payload[
        "extra_assets"] == []


@pytest.mark.live_solve
def test_the_report_block_shows_scaled_part_costs_and_a_typed_cod(solved):
    """Review notes 1, 2: after `scale_capex` each part's overnight cost is the scaled one from
    `case.assets` (the per-unit cost is labelled as passed); a typed `cod_by_asset` entry over a
    different build year is stated as typed, not "within its build year"."""
    from services.finance.case import scale_capex
    from services.finance.engine import run_case
    from services.finance.report import assemble_finance_sections

    n, cfg = solved
    cod = date(2027, 7, 1)
    fin = _fin(financial_close=date(2027, 1, 1), cod_by_asset={"pv": cod, "bess": cod, "trf": cod})
    case = scale_capex(_build(n, cfg, fin, extras=(_ext(build_year=2028), _mk(CABLE, build_year=2027))),
                       1.2)
    by = {b["name"]: b for b in assemble_finance_sections(run_case(case), case)
          .sections["project"].payload["extra_assets"]}
    (part,) = by["trf"]["parts"]
    assert part["upfront_per_unit_as_passed"] == 1_800_000.0
    assert part["overnight_cost"] == pytest.approx(1.2 * 1_800_000.0)
    assert by["trf"]["overnight_cost"] == pytest.approx(1.2 * 1_800_000.0)
    assert by["feeder_cable"]["parts"][0]["overnight_cost"] == pytest.approx(1.2 * 2.5 * 90_000.0)
    assert "typed in cod_by_asset" in by["trf"]["cod"] and "within" not in by["trf"]["cod"]
    assert "within its build year 2027" in by["feeder_cable"]["cod"]


# ── gate round 1: the campus producer's shape (#97) ─────────────────────────


def test_a_name_with_colons_keeps_its_tax_classes_and_itc_flags_its_own():
    """A depreciation class is `<asset>:<class>` and the class has no ':', so the asset is
    everything before the LAST ':' — `campus:CAP_33_5M#1:afa_20` is the extra's, not `campus`'s."""
    from services.finance.engine import _with_itc_classes
    from services.finance.tax import DepreciationClass, TaxLayer, _vintage_classes

    mine = DepreciationClass("campus:CAP_33_5M#1:afa_20", 0.5, (0.05,) * 20)
    other = DepreciationClass("campus:afa_10", 0.5, (0.1,) * 10)          # an asset named campus
    layer = TaxLayer(name="corp", rate=0.25, depreciation=(mine, other))
    assert _vintage_classes(layer, (3, 1_000.0, "campus:CAP_33_5M#1")) == \
        (dataclasses.replace(mine, share=1.0),)
    assert _vintage_classes(layer, (3, 1_000.0, "campus")) == (dataclasses.replace(other, share=1.0),)
    (got,) = _with_itc_classes((layer,), ("campus",))
    assert [c.itc_reduces for c in got.depreciation] == [False, True]


def test_the_lcos_reads_only_its_own_terminal_reasons_beside_a_colon_named_extra():
    """`terminal_needs_part_lifetimes:campus:X#1` is the extra's reason, never the storage
    asset `campus`'s (the LCOS matched `split(":")[1]`)."""
    from services.asset_schema.access import UpfrontPart
    from services.finance.case import (
        AssetFinance, FinanceCase, LpBasis, StorageYear, Template, TemplateLine,
    )
    from services.finance.engine import run_case
    from services.finance.tax import DepreciationClass, TaxLayer, sl_half_year

    extra = _ext(name="campus:X#1", parts=(UpfrontPart("a", 100.0, 40.0, 0.0),
                                            UpfrontPart("b", 100.0, 40.0, 0.0)))
    fin = _fin(cod_by_asset={}, degradation_by_asset={"campus": 0.0},
               replacement_capex=[(2035, "campus:X#1", 50.0)],
               terminal_value={"method": "remaining_life_annuity"})
    case = FinanceCase(
        inputs=fin, owner="o", base_year=2030, cod=COD,
        templates=(Template(2030, (TemplateLine("bill", "energy_import", 100_000.0, "tariff"),),
                            storage={"campus": StorageYear(900.0, 1000.0, 1.0, 0.0)}),),
        assets=(AssetFinance("campus", "StorageUnit", 500_000.0, 20.0, "battery"),
                extra.asset_finance()), extra_assets=(extra,), lp_basis=LpBasis(0.07))
    r = run_case(case, layers=(TaxLayer("corp", 0.25, (DepreciationClass(
        "all", 1.0, sl_half_year(10)),)),))
    assert "terminal_needs_part_lifetimes:campus:X#1" in r.op.reasons["terminal"]
    assert "terminal_needs_part_lifetimes:campus:X#1" not in r.lcos["assets"]["campus"]["reasons"]


def _campus_shaped(build_year=2030):
    """Entries exactly in `extra_owner_assets()`'s documented shape (#97), `meta` included."""
    def entry(lib_id, kind, basis, quantity, cost, life, fom, units, length=None):
        return {"name": f"campus:{lib_id}#1", "kind": kind, "basis": basis, "quantity": quantity,
                "parts": [{"name": "investment", "upfront_per_unit": cost, "lifetime": life,
                           "fom_share": fom}],
                "build_year": build_year, "source": "campus_study", "source_hash": HASH,
                "meta": {"need": f"{kind} N", "library_id": lib_id, "units": units,
                         "length_km": length, "currency": "EUR", "price_year": 2026,
                         "provenance": "assumed", "illustrative": True}}
    return [entry("TR_132_33_40", "transformer", "lump", 1.0, 1_800_000.0, 40.0, 0.015, 1),
            entry("CB_33_AL95", "cable", "per_km", 2.5, 90_000.0, 40.0, 0.005, 1, 2.5),
            entry("SG_132_31p5", "switchgear", "per_bay", 3.0, 450_000.0, 40.0, 0.01, 3)]


def _from_dicts(entries):
    from services.finance.case import ExtraOwnerAsset

    names = [f.name for f in dataclasses.fields(ExtraOwnerAsset) if f.default is dataclasses.MISSING]
    return tuple(ExtraOwnerAsset(**{k: d[k] for k in names}) for d in entries)


@pytest.mark.live_solve
def test_the_campus_producer_shape_runs_through_the_case_and_the_report(solved):
    from services.finance.engine import run_case
    from services.finance.report import assemble_finance_sections

    n, cfg = solved
    extras = _from_dicts(_campus_shaped())
    fin = _fin(currency_year=2026, contingency_share=0.1)
    base = run_case(_build(n, cfg, fin))
    case = _build(n, cfg, fin, extras=extras)
    r = run_case(case)
    total = 1_800_000.0 + 2.5 * 90_000.0 + 3 * 450_000.0
    assert float(r.op.capex.sum()) == pytest.approx(float(base.op.capex.sum()) + 1.1 * total / 1.02)
    by = {a.name: a for a in case.assets}
    assert by["campus:SG_132_31p5#1"].overnight_cost == pytest.approx(1_350_000.0)
    assert by["campus:CB_33_AL95#1"].component == "campus:cable"
    assert "cod_from_build_year:campus:TR_132_33_40#1" in case.flags
    assert "extra_asset_money_year_unstated" not in case.flags
    block = {b["name"]: b for b in assemble_finance_sections(r, case)
             .sections["project"].payload["extra_assets"]}
    assert set(block) == {"campus:TR_132_33_40#1", "campus:CB_33_AL95#1", "campus:SG_132_31p5#1"}
    assert block["campus:CB_33_AL95#1"]["overnight_cost"] == pytest.approx(225_000.0)
    assert block["campus:SG_132_31p5#1"]["basis"] == "per_bay"


@pytest.mark.live_solve
def test_the_real_campus_producer_feeds_the_case(solved, hub):  # noqa: F811 (a fixture)
    """#97's `extra_owner_assets` on its own test fixture (a campus hub project with a hand-made
    investment run), through `build_finance_case` and `run_case`."""
    from services import campus_electrical_service as ce
    from services.finance.engine import run_case
    from tests.test_campus_electrical_service import fake_investment, inv_row

    fake_investment(hub, [inv_row("transformer T", "TR_132_33_40", "transformer", 1),
                          inv_row("cable CBL_1", "CB_33_AL95", "cable", 1, length_km=2.5),
                          inv_row("switchgear G", "SG_132_31p5", "switchgear", 3)])
    entries = ce.extra_owner_assets(hub)
    assert all("meta" in d for d in entries)
    extras = _from_dicts(entries)
    n, cfg = solved
    fin = _fin(currency_year=2025)
    r = run_case(_build(n, cfg, fin, extras=extras))
    base = run_case(_build(n, cfg, fin))
    want = sum(e.quantity * e.parts[0].upfront_per_unit for e in extras)
    assert want == pytest.approx(1_453_600.0 + 2.5 * 123_700.0 + 3 * 343_600.0)
    assert float(r.op.capex.sum()) == pytest.approx(float(base.op.capex.sum()) + want / 1.02)


@pytest.mark.live_solve
def test_an_unstated_currency_year_with_extras_is_flagged_and_the_text_softened(solved):
    from services.finance.engine import run_case
    from services.finance.report import assemble_finance_sections

    n, cfg = solved
    case = _build(n, cfg, _fin(), extras=(_ext(),))                 # currency_year None
    assert "extra_asset_money_year_unstated" in case.flags
    (b,) = assemble_finance_sections(run_case(case), case).sections["project"].payload[
        "extra_assets"]
    assert "not stated" in b["money_year"] and "converted" not in b["money_year"]
    assert "currency" in b["money_year"].split("not stated", 1)[1]    # the route still checks it
    stated = _build(n, cfg, _fin(currency_year=2026), extras=(_ext(),))
    assert "extra_asset_money_year_unstated" not in stated.flags
    assert "extra_asset_money_year_unstated" not in _build(n, cfg, _fin()).flags   # no extras


def test_a_case_without_other_parties_keeps_its_master_hash():
    """K4 (GK B): `party_scope=()` is left out of the hash; a scope enters it,
    since the report reads it."""
    from services.results.finance_case import _canon, finance_case_hash

    plain = _hash_fixture(party_scope=())
    assert "party_scope" not in _canon(plain)
    assert finance_case_hash(plain) == "64e7a34307ea1af3"                  # master 546f2cb
    scoped = _hash_fixture(party_scope=(("tenant", None),))
    assert finance_case_hash(scoped) != "64e7a34307ea1af3"
