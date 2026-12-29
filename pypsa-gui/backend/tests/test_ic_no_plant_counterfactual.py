# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""A plant with no load is compared with no plant (owner decision TRIAGE-1201,
template-e2e 64), or, on the site-today basis when the baseline keeps a supply
asset, with the existing equipment only (GK B plan GO). The adapter flags it;
the report, the workbook and the report chapter say it in the words pinned in
`frontend/src/pages/results/investment/comparedWith.json`, never an energy bill;
the flags leave the case hash alone, so stored cases stay current."""

from __future__ import annotations

import dataclasses
import io
import json
import pathlib
import sys
from types import SimpleNamespace

import pytest

from services import flow_scope
from services.finance import report as R
from services.finance.baseline_text import NO_LOAD_BASIS, STATED_BY_BASIS, flag_text
from services.results import finance_case as FC
from tests.test_finance_case_adapter import F6_VF, _case, _f6_com, _f6_network, _fin
from tests.test_value_flow_reconciliation import _solve

BACKEND = pathlib.Path(__file__).resolve().parents[1]
WORDS = json.loads(
    (
        BACKEND.parent / "frontend/src/pages/results/investment/comparedWith.json"
    ).read_text(encoding="utf-8")
)
FLAG_OF = {
    "no_plant": "counterfactual_no_plant",
    "existing_only": "counterfactual_existing_only",
}


def _block(monkeypatch, flags):
    for name in ("_avoided_co2", "_incremental_split", "_lost_product"):
        monkeypatch.setattr(R, name, lambda *_: None)
    result = SimpleNamespace(flags=flags, reasons={}, metrics={})
    template = SimpleNamespace(lines=[], first_year=2030)
    case = SimpleNamespace(
        counterfactual=[template],
        templates=[template],
        counterfactual_hash=None,
        inputs=SimpleNamespace(currency="EUR"),
    )
    return R._counterfactual_block(result, case)


# ── the words (N5) ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("kind", ["no_plant", "existing_only"])
@pytest.mark.parametrize("basis", [[], ["counterfactual_basis:site_today"]])
def test_the_no_load_flag_names_its_comparison_on_either_basis(
    monkeypatch, kind, basis
):
    block = _block(monkeypatch, [*basis, FLAG_OF[kind]])
    assert block["no_load_basis"] == kind
    assert block["basis"] == f"compared with {WORDS[kind]}"
    assert "bill" not in block["basis"] and "; " not in block["basis"]
    # The basis code the gates read is unchanged.
    assert block["counterfactual_basis"] == ("site_today" if basis else "analytic")


def test_a_site_with_load_keeps_its_bill_sentence(monkeypatch):
    block = _block(monkeypatch, [])
    assert block["no_load_basis"] is None
    assert "bill" in block["basis"]


@pytest.mark.parametrize("kind", ["no_plant", "existing_only"])
def test_the_workbook_and_the_report_chapter_say_the_same_words(monkeypatch, kind):
    import openpyxl

    from services.finance.export_xlsx import build_workbook
    from services.reports import chapters
    from tests.test_finance_export_xlsx import _report, _values
    from tests.test_report_chapters import _collect
    from tests.test_chat_tools_investment_case import _report as _ic_report

    cf = _block(monkeypatch, [FLAG_OF[kind]])
    words = f"compared with {WORDS[kind]}"
    rep = _report()
    rep.sections["project"].payload["counterfactual"] = cf
    wb = openpyxl.load_workbook(io.BytesIO(build_workbook(rep)))
    rows = {r[0]: r[1] for r in _values(wb["Summary"]) if r[0] == "Compared with"}
    assert rows["Compared with"] == words
    ic = _ic_report()
    ic["sections"]["project"]["payload"]["counterfactual"] = cf
    ev = _collect(ic_report=ic)
    assert dict(ev.tables["investment_case"].rows)["Compared with"] == words
    lines = chapters.investment_disclosures(ev.sections[chapters.INVESTMENT].payload)
    assert f"Investment case — the incremental figures are {words}." in lines
    assert not any("; " in ln for ln in lines if words in ln)


# ── the flag text and the stated set (N4) ─────────────────────────────────────


def test_the_no_load_flags_have_no_note_of_their_own():
    assert (
        STATED_BY_BASIS
        == FC._NO_LOAD_FLAGS
        == set(NO_LOAD_BASIS)
        == set(FLAG_OF.values())
    )
    assert {NO_LOAD_BASIS[f]: f for f in NO_LOAD_BASIS} == FLAG_OF
    for f in STATED_BY_BASIS:
        assert flag_text(f) is None
    stated = json.loads(
        (
            BACKEND.parent
            / "frontend/src/pages/results/investment/projectFlagKeys.json"
        ).read_text(encoding="utf-8")
    )["stated"]
    assert STATED_BY_BASIS <= set(stated)


# ── the rule (N1) ─────────────────────────────────────────────────────────────


def _plan(kept=(), fixed=()):
    return SimpleNamespace(kept=tuple(kept), fixed=tuple(fixed), removed=())


def test_the_rule_on_a_network_with_no_load():
    import pypsa

    n = pypsa.Network()
    n.add("Bus", "b")
    assert FC._no_load_flag(n) == "counterfactual_no_plant"
    assert FC._no_load_flag(n, _plan()) == "counterfactual_no_plant"
    # The baseline keeps a supply asset: the existing equipment only.
    for comp in ("Generator", "StorageUnit", "Store"):
        assert (
            FC._no_load_flag(n, _plan(kept=[(comp, "x")]))
            == "counterfactual_existing_only"
        )
        assert (
            FC._no_load_flag(n, _plan(fixed=[(comp, "x", 2.0)]))
            == "counterfactual_existing_only"
        )
        assert (
            FC._no_load_flag(n, _plan(fixed=[(comp, "x", 0.0)]))
            == "counterfactual_no_plant"
        )
    # A kept meter or a link is not a supply asset.
    assert (
        FC._no_load_flag(n, _plan(kept=[("Link", "x")], fixed=[("Link", "y", 3.0)]))
        == "counterfactual_no_plant"
    )
    n.add("Load", "l", bus="b", p_set=1.0)
    assert FC._no_load_flag(n) is None
    assert FC._no_load_flag(n, _plan(kept=[("Generator", "x")])) is None


def test_the_rule_on_a_real_baseline_plan():
    """`plan_baseline` itself: an owned extendable generator built beyond its
    existing size is removed down to that size (kept above zero), and the
    comparison is the existing equipment only; built from nothing, no plant."""
    import pypsa

    from services.results.baseline import plan_baseline

    def plan(start):
        n = pypsa.Network()
        n.add("Bus", "b")
        n.add(
            "Generator",
            "pv",
            bus="b",
            p_nom=start,
            p_nom_extendable=True,
            overnight_cost=1e6,
        )
        n.generators.loc["pv", "p_nom_opt"] = 5.0
        return n, plan_baseline(n, [("Generator", "pv")])

    n, kept = plan(2.0)
    assert ("Generator", "pv", 2.0) in kept.removed
    assert FC._no_load_flag(n, kept) == "counterfactual_existing_only"
    n, none = plan(0.0)
    assert ("Generator", "pv", 0.0) in none.removed
    assert FC._no_load_flag(n, none) == "counterfactual_no_plant"


def test_every_shipped_template_flags_exactly_where_the_registry_says_no_load():
    sys.path.insert(0, str(BACKEND / "project_templates"))
    import eh_templates as T

    seen = set()
    for tid, build in sorted(T.BUILDERS.items()):
        n = build()
        registry = flow_scope.no_load_plant(T.TEMPLATE_META.get(tid), len(n.loads))
        assert (FC._no_load_flag(n) is not None) == registry, tid
        seen.add(registry)
    assert seen == {True, False}


# ── the hash (N2) ─────────────────────────────────────────────────────────────


@pytest.mark.live_solve
def test_a_site_with_no_load_is_flagged_and_keeps_its_case_hash(reset_backend):
    n = _f6_network()
    n.remove("Load", "load")
    n, cfg = _solve(n, _f6_com(vf=F6_VF))
    case = _case(n, cfg, _fin())
    assert "counterfactual_no_plant" in case.flags
    # A case stored before the flag hashes the same: its report and business case stay current.
    before = dataclasses.replace(
        case, flags=tuple(f for f in case.flags if f not in FC._NO_LOAD_FLAGS)
    )
    assert FC.finance_case_hash(before) == FC.finance_case_hash(case)
    assert case.counterfactual_hash == before.counterfactual_hash
    # With its load, the same site is not flagged.
    n2, cfg2 = _solve(_f6_network(), _f6_com(vf=F6_VF))
    assert not FC._NO_LOAD_FLAGS & set(_case(n2, cfg2, _fin()).flags)


#: finance_case_hash on master 583ea512 (before template-e2e 64) of the hand case in
#: test_bess_degradation, with these flags (GK B N2 golden).
MASTER_HASHES = {
    (): "cf4b534c52763436",
    ("counterfactual_basis:site_today", "baseline_removed:bess"): "8dac64fce0302f27",
    ("load_shed_excluded:1.5",): "c129b830b961c971",
}


@pytest.mark.parametrize("flags", list(MASTER_HASHES))
def test_every_case_hashes_as_on_master_with_or_without_a_no_load_flag(flags):
    from tests.test_bess_degradation import _case

    # The case the hashes were taken from stated a loss of 0.
    case = _case(None)
    stated = case.inputs.model_copy(update={"degradation_by_asset": {"bess": 0.0}})
    case = dataclasses.replace(case, inputs=stated)
    assert (
        FC.finance_case_hash(dataclasses.replace(case, flags=flags))
        == MASTER_HASHES[flags]
    )
    # The no-load flags leave the hash alone, wherever they sit in the list.
    for f in sorted(FC._NO_LOAD_FLAGS):
        for with_flag in ((*flags, f), (f, *flags)):
            assert (
                FC.finance_case_hash(dataclasses.replace(case, flags=with_flag))
                == MASTER_HASHES[flags]
            )
    # Any other new flag still moves it.
    assert (
        FC.finance_case_hash(dataclasses.replace(case, flags=(*flags, "x")))
        != MASTER_HASHES[flags]
    )


def test_a_site_with_load_keeps_each_basis_sentence(monkeypatch):
    """The basis choice `_basis_key` took over from the inline expression (mutant survivor)."""
    today = _block(monkeypatch, ["counterfactual_basis:site_today"])["basis"]
    relaxed = _block(
        monkeypatch, ["counterfactual_basis:site_today", "baseline_island_rows_relaxed"]
    )["basis"]
    assert (today, relaxed) == (
        R.BASIS_TEXT["site_today"],
        R.BASIS_TEXT["site_today_no_island"],
    )
    assert (
        _block(monkeypatch, ["baseline_island_rows_relaxed"])["basis"]
        == R.BASIS_TEXT["analytic"]
    )


def test_other_flags_keep_their_notes():
    """The no-load guard in `flag_text` skips only the no-load flags (mutant survivor)."""
    assert flag_text("baseline_island_rows_relaxed")
    assert flag_text("baseline_typing_mismatch:pv")


@pytest.mark.live_solve
def test_a_no_load_site_today_case_that_keeps_a_battery_is_the_existing_equipment_only(
    reset_backend,
):
    """GK B on #2641: through `build_finance_case` with a real baseline. The site's
    existing battery is kept by `plan_baseline`, the priced PV is removed; with no
    Load, the case is compared with the existing equipment only."""
    from services.finance.engine import run_case
    from services.results import baseline as B
    from tests.test_finance_baseline import _baseline_case, _site
    from tests.test_finance_baseline import _solve as _solve_site

    B.clear_cache()
    try:
        n, com = _site(pv_cost=500_000.0)
        n.remove("Load", list(n.loads.index))
        n, cfg = _solve_site(n, com)
        case, base = _baseline_case(n, cfg)
        assert ("StorageUnit", "bess") in base.plan.kept
        assert "counterfactual_basis:site_today" in case.flags
        assert "counterfactual_existing_only" in case.flags
        assert "counterfactual_no_plant" not in case.flags
        result = run_case(case)
        assert "counterfactual_existing_only" in result.flags
        block = R._counterfactual_block(result, case)
        assert block["no_load_basis"] == "existing_only"
        assert block["basis"] == f"compared with {WORDS['existing_only']}"
    finally:
        B.clear_cache()
