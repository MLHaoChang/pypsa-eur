# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""IRR-NOTE-1: an IRR that hangs on the income after a very small first payment is marked."""

import numpy as np
import pytest
from scipy.optimize import brentq

from services.finance.irr_note import early_income_irr, flag, note, notes
from services.finance.metrics import irr


def _case(investment, income, years):
    """Yearly amounts: ``{year: paid}`` and ``[(from, to, a year)]``."""
    paid, earned = np.zeros(years), np.zeros(years)
    for year, amount in investment.items():
        paid[year] = amount
    for start, end, amount in income:
        earned[start : end + 1] += amount
    cash = earned - paid
    return cash, paid, irr(cash)[0]


def _year_one(investment, income):
    return _case(investment, [(1, 1, income), (5, 19, 6)], 20)


# Finance's own results for the first three.
@pytest.mark.parametrize(
    "investment, income, years, value, without, marked",
    [
        ({0: 2, 4: 60}, [(1, 1, 8), (5, 19, 6)], 20, 0.0757, 0.0496, True),
        ({0: 2, 5: 60}, [(1, 5, 2), (6, 20, 6)], 21, 0.0805, 0.0541, True),
        ({0: 8, 5: 92}, [(1, 5, 0.96), (6, 25, 12)], 26, 0.1043, 0.0977, False),
    ],
)
def test_the_income_before_the_next_large_investment(
    investment, income, years, value, without, marked
):
    cash, paid, own = _case(investment, income, years)
    assert own == pytest.approx(value, abs=5e-5)
    later = max(investment)
    left = np.where((np.arange(years) >= 1) & (np.arange(years) < later), 0.0, cash)
    assert irr(left)[0] == pytest.approx(without, abs=5e-5)
    found = early_income_irr(cash, paid, own)
    assert (found is not None) is marked
    if marked:
        assert found["irr_without_early_income"] == irr(left)[0]
        assert found["first_payment_share"] == pytest.approx(2 / 62)


def test_a_small_stage_does_not_end_the_period_and_stays_paid():
    investment = {0: 2, 2: 5, 5: 60}
    cash, paid, own = _case(investment, [(1, 5, 3), (6, 20, 6)], 21)
    found = early_income_irr(cash, paid, own)
    by_hand = [-2, 0, -5, 0, 0, 3 - 60] + [6] * 15
    assert found["irr_without_early_income"] == pytest.approx(irr(by_hand)[0])
    assert found["large_later"] is True


def test_an_investment_of_a_tenth_ends_the_period():
    """10 of 100 in year 2 is large, 9.9 is not."""
    for amount, last in ((10, 1), (9.9, 4)):
        cash, paid, own = _case(
            {0: 2, 2: amount, 5: 98 - amount}, [(1, 1, 16), (2, 5, 4), (6, 25, 8)], 26
        )
        left = [-p if 1 <= y <= last else c for y, (c, p) in enumerate(zip(cash, paid))]
        found = early_income_irr(cash, paid, own)
        assert found["irr_without_early_income"] == pytest.approx(irr(left)[0])


def test_without_a_later_large_investment_only_the_first_year_goes():
    investment = {0: 2, **{y: 4.9 for y in range(3, 23)}}
    cash, paid, own = _case(investment, [(1, 1, 20), (2, 24, 8)], 25)
    found = early_income_irr(cash, paid, own)
    assert found["irr_without_early_income"] == pytest.approx(
        irr([-2, 0, *cash[2:]])[0]
    )
    assert "Without the first year's income the IRR would be" in note(
        found, own, npv_established=True
    )


@pytest.mark.parametrize("first, marked", [(9.9, True), (10.1, False)])
def test_the_share_limit(first, marked):
    cash, paid, own = _case({0: first, 4: 100 - first}, [(1, 1, 40), (5, 19, 10)], 20)
    left = irr(np.where(np.arange(20) == 1, 0.0, cash))[0]
    assert left is None or own - left > 0.25 * own  # so only the share decides
    assert (early_income_irr(cash, paid, own) is not None) is marked


@pytest.mark.parametrize("fall, marked", [(0.24, False), (0.26, True)])
def test_the_fall_limit(fall, marked):
    """The income of year one that makes the IRR fall by just this share without it."""
    investment = {0: 2, 4: 60}
    left = _year_one(investment, 0)[2]
    income = brentq(
        lambda x: 1 - left / _year_one(investment, x)[2] - fall, 0.1, 12, xtol=1e-9
    )
    assert (early_income_irr(*_year_one(investment, income)) is not None) is marked


def test_no_irr_left_is_marked():
    """Without the early income the cash never turns positive."""
    found = early_income_irr([-1.0, 5.0, -19.0], [1, 0, 19], 3.0)
    assert found["irr_without_early_income"] is None
    assert note(found, 3.0, npv_established=False) == (
        "The first payment is 5.0 % of all investment. The IRR is 300.0 %, but without the "
        "income before the next large investment there would be none."
    )


@pytest.mark.parametrize("value", [None, -0.05, 0.0])
def test_only_an_irr_above_zero(value):
    cash, paid, _ = _year_one({0: 2, 4: 60}, 8)
    assert early_income_irr(cash, paid, value) is None


def test_income_before_the_first_payment_is_no_first_year():
    cash, paid, own = _case({1: 2, 5: 60}, [(0, 0, 0.1), (2, 2, 8), (6, 20, 6)], 21)
    left = np.where(np.arange(21) == 2, 0.0, cash)
    found = early_income_irr(cash, paid, own)
    assert found["irr_without_early_income"] == irr(left)[0]


@pytest.mark.parametrize(
    "cash, paid",
    [
        ([1, 2, 3], [0, 0, 0]),  # nothing paid
        ([-1, 2, 3], [0, 0, 0]),  # no investment
        ([1, 2, 3], [1, 0, 0]),  # never negative
        ([-1, -2, -3], [1, 0, 0]),  # never positive
    ],
)
def test_a_case_with_no_such_payment_is_not_marked(cash, paid):
    assert early_income_irr(cash, paid, 0.1) is None


def test_the_words_travel_in_the_flags():
    found = {
        "first_payment_share": 0.03,
        "irr_without_early_income": 0.09,
        "large_later": True,
    }
    flags = ["payback_not_sustained", flag("project_pre_tax", found)]
    words = (
        "The first payment is 3.0 % of all investment. Without the income before the next "
        "large investment the IRR would be 9.0 % instead of 24.0 %."
    )
    metrics = {"project_pre_tax_irr": 0.24, "project_pre_tax_npv": -1.0}
    assert notes(flags, metrics) == {
        "project_pre_tax": words + " The net present value is the better guide."
    }
    alone = flag("project_pre_tax", {**found, "large_later": False})
    assert (
        "Without the first year's income" in notes([alone], metrics)["project_pre_tax"]
    )
    # An NPV that is not established is no guide.
    metrics["project_pre_tax_npv"] = None
    assert notes(flags, metrics) == {"project_pre_tax": words}


def test_each_irr_is_tested_on_its_own_cash_and_the_note_reaches_the_figures(
    monkeypatch,
):
    """The project pays the whole investment, equity pays it less the loan."""
    from services.finance import engine
    from services.finance.business_case import kpis, pnl
    from services.finance.report import _project_payload
    from tests import test_business_case_engine as B

    found = {
        "first_payment_share": 0.03,
        "irr_without_early_income": None,
        "large_later": True,
    }
    asked = []

    def spy(cash, investment, value):
        asked.append((cash, investment, value))
        return found

    monkeypatch.setattr(engine, "early_income_irr", spy)
    loan = B.DebtTranche(
        kind="term_loan",
        amount=300.0,
        rate=0.05,
        tenor_years=4,
        upfront_fee=0.0,
        dsra_months=0,
        grace_years=0,
        commitment_fee=0.0,
    )
    bc, r = B._run(
        B._inputs(B._line(price=200.0), B._capex(refresh_years=2.0)), B._ic(debt=[loan])
    )
    capex = r.op.capex + r.op.stage_capex  # the refresh is a replacement
    series = (
        "project_post_tax",
        "project_pre_tax",
        "equity_post_tax",
        "equity_pre_tax",
    )
    assert len(asked) == 4
    for (cash, paid, value), key in zip(asked, series):
        assert cash is r.cash[key] and value == r.metrics[f"{key}_irr"]
        assert paid.sum() == pytest.approx(
            capex.sum() - (300.0 if key.startswith("equity") else 0.0)
        )
    said = _project_payload(r, bc.case)["irr_notes"]
    assert set(said) == set(series)
    k = kpis(r, pnl(r))
    assert k["project_irr"].status == "ok" and k["project_irr"].value is not None
    assert k["project_irr"].reason == said["project_post_tax"]
    assert k["equity_irr"].reason == said["equity_post_tax"]


def test_a_stored_case_from_before_gets_the_note_when_it_is_read(monkeypatch):
    """Its yearly cash and capex lines give the note a new run gives, for each IRR."""
    from models.finance import DebtTranche
    from routers.projects import _RESULTS_STATE_SCHEMA, _unwrap_results_state
    from services.finance import irr_note
    from services.finance.report import _cashflow_lines, _project_payload
    from tests import test_business_case_engine as B

    monkeypatch.setattr(irr_note, "FIRST_PAYMENT_SHARE", 9.0)  # so every IRR has one
    monkeypatch.setattr(irr_note, "IRR_FALL", -9.0)
    loan = DebtTranche(
        kind="term_loan",
        amount=300.0,
        rate=0.05,
        tenor_years=4,
        upfront_fee=0.0,
        dsra_months=0,
        grace_years=0,
        commitment_fee=0.0,
    )
    bc, r = B._run(
        B._inputs(B._line(price=200.0), B._capex(refresh_years=2.0)), B._ic(debt=[loan])
    )

    def stored():
        payload = _project_payload(r, bc.case)
        now = payload.pop("irr_notes", None)
        lines = [x.model_dump(mode="json") for x in _cashflow_lines(r, bc.case, {})]
        return now, {
            "sections": {"project": {"payload": payload}},
            "cashflow_lines": lines,
        }

    now, old = stored()
    assert set(now) == {
        "project_post_tax",
        "project_pre_tax",
        "equity_post_tax",
        "equity_pre_tax",
    }
    for raw in (
        {"investment_case_report": old},
        {
            "__schema__": _RESULTS_STATE_SCHEMA,
            "data": {"investment_case_report": stored()[1]},
        },
    ):
        read = _unwrap_results_state(raw)["investment_case_report"]
        assert read["sections"]["project"]["payload"]["irr_notes"] == now
    # A sound one stays as it is, and so does a report that lacks the yearly cash.
    monkeypatch.undo()
    for change in ({}, {"cash": {}}, {"cash": None}, {"years": None}):
        sound = stored()[1]
        sound["sections"]["project"]["payload"].update(change)
        read = _unwrap_results_state({"investment_case_report": sound})
        assert (
            "irr_notes"
            not in (read["investment_case_report"]["sections"]["project"]["payload"])
        )
    assert _unwrap_results_state({"investment_case_report": None}) == {
        "investment_case_report": None
    }


def _stored(**payload):
    """2 paid, 8 earned, 60 paid in year 4, of which a loan pays 1 and 10."""
    cash, paid, own = _year_one({0: 2, 4: 60}, 8)
    equity = cash.copy()
    equity[0], equity[4] = -1, -50
    lines = [(0, -2, "capex"), (4, -60, "stage_capex"), (9, -3, "replacement_capex")]
    lines += [(0, 1, "debt_draws"), (4, 10, "debt_draws")]
    return {
        "sections": {
            "project": {
                "payload": {
                    "years": list(range(20)),
                    "cash": {
                        "project_pre_tax": list(cash),
                        "equity_pre_tax": list(equity),
                    },
                    "project_pre_tax_irr": own,
                    "equity_pre_tax_irr": irr(equity)[0],
                    "project_pre_tax_npv": 1.0,
                    "equity_pre_tax_npv": None,
                    **payload,
                }
            }
        },
        "cashflow_lines": [
            {"year": y, "amount": a, "provenance": {"source": s}} for y, a, s in lines
        ],
    }


def test_a_stored_case_takes_what_each_owner_pays():
    from services.finance.report import add_irr_notes

    def read(**payload):
        stored = _stored(**payload)
        add_irr_notes(stored)
        return stored["sections"]["project"]["payload"].get("irr_notes")

    said = read()
    assert said["project_pre_tax"].startswith("The first payment is 3.2 % of all")
    assert said["project_pre_tax"].endswith(
        " The net present value is the better guide."
    )
    assert said["equity_pre_tax"].startswith("The first payment is 2.0 % of all")
    assert not said["equity_pre_tax"].endswith("guide.")
    # What the case itself said stays; a year without cash is no yearly cash.
    assert read(irr_notes={"project_pre_tax": "its own"}) == {
        "project_pre_tax": "its own"
    }
    cash = _stored()["sections"]["project"]["payload"]["cash"]
    cash["project_pre_tax"][7] = None
    assert set(read(cash=cash)) == {"equity_pre_tax"}


def test_a_stored_business_case_takes_its_notes_from_its_own_rows():
    from routers.projects import _unwrap_results_state
    from services.finance.business_case import add_irr_notes

    cash, _, own = _year_one({0: 2, 4: 60}, 8)
    equity = cash.copy()
    equity[0], equity[4] = -1, -50
    zeros = [0.0] * 20

    def at(first, later):
        return [float(first), 0.0, 0.0, 0.0, float(later)] + zeros[5:]

    def read(**project):
        rows = {
            "project_post_tax": list(cash),
            "equity_post_tax": list(equity),
            "capex": at(2, 0),
            "stage_capex": at(0, 60),
            "draws": at(1, 10),
        }
        kpis = {
            "project_irr": {"value": own, "status": "ok", "reason": None, **project},
            "equity_irr": {"value": irr(equity)[0], "status": "ok", "reason": None},
            "project_npv": {"value": 1.0, "status": "ok"},
            "equity_npv": {"value": None, "status": "not_established"},
        }
        # As the project's stored results are read.
        stored = {"business_case_report": {"pnl": {"rows": rows}, "kpis": kpis}}
        return _unwrap_results_state(stored)["business_case_report"]["kpis"]

    said = read()
    assert said["project_irr"]["reason"].startswith("The first payment is 3.2 % of all")
    assert said["project_irr"]["reason"].endswith("is the better guide.")
    assert said["equity_irr"]["reason"].startswith("The first payment is 2.0 % of all")
    assert not said["equity_irr"]["reason"].endswith("guide.")
    assert read(reason="its own")["project_irr"]["reason"] == "its own"
    assert read(value=None, status="not_established")["project_irr"]["reason"] is None
    for broken in (None, {}, {"pnl": None}, {"pnl": {"rows": {}}, "kpis": {}}):
        add_irr_notes(broken)


def test_no_stored_report_stops_a_project_from_opening():
    """An odd number costs the report its note, and every other stored result stays."""
    from routers.projects import _unwrap_results_state

    line = {"amount": 1.0, "provenance": {"source": "capex"}}
    for lines in (
        [line | {"year": 10**400}],
        [line | {"year": float("inf")}],
        [line | {"year": 2030, "amount": 10**400}],
    ):
        stored = _stored() | {"cashflow_lines": lines}
        read = _unwrap_results_state({"investment_case_report": stored, "other": 1})
        assert read["other"] == 1
        assert "irr_notes" not in _payload_of(read["investment_case_report"])
    huge = {
        "pnl": {
            "rows": {
                "project_post_tax": [-1.0, 10**400],
                "capex": [1.0, 0.0],
                "stage_capex": [0.0, 0.0],
            }
        },
        "kpis": {"project_irr": {"value": 10**400, "status": "ok", "reason": None}},
    }
    assert _unwrap_results_state({"business_case_report": huge, "other": 1})["other"]


def _payload_of(report):
    return report["sections"]["project"]["payload"]


def test_a_stored_report_with_thousands_of_years_gets_no_note():
    from services.finance.irr_note import MAX_YEARS, early_income_irr

    cash, investment, value = _year_one({0: 2, 4: 60}, 8)
    assert early_income_irr(cash, investment, value)
    more = np.zeros(MAX_YEARS)
    assert (
        early_income_irr(np.append(cash, more), np.append(investment, more), value)
        is None
    )


@pytest.mark.parametrize(
    "kept",
    [
        "a text",
        ["project_post_tax"],
        {"project_post_tax": 3, "another": "a note", 7: "a note"},
        {"project_post_tax": "half a pair \ud800"},
        {"project_post_tax": " "},
    ],
)
def test_a_stored_note_that_is_no_text_is_not_there(kept):
    import json

    from routers.projects import _unwrap_results_state
    from services.finance.irr_note import note_of, stored_notes

    assert stored_notes({"irr_notes": kept}) == {}
    assert note_of({"irr_notes": kept}, "project_post_tax") is None
    # On opening, the case's own figures give the note again, and what can't be read is gone.
    read = _unwrap_results_state({"investment_case_report": _stored(irr_notes=kept)})
    notes = _payload_of(read["investment_case_report"])["irr_notes"]
    assert set(notes) == {"project_pre_tax", "equity_pre_tax"}
    json.dumps(notes, ensure_ascii=False).encode()


def test_a_stored_note_is_cut_to_a_few_hundred_characters():
    from services.finance.irr_note import MAX_NOTE, stored_notes

    kept = {"project_post_tax": "x" * 5000, "equity_post_tax": "its own"}
    assert stored_notes({"irr_notes": kept}) == {
        "project_post_tax": "x" * MAX_NOTE,
        "equity_post_tax": "its own",
    }


def test_the_readers_of_a_stored_note_take_only_text():
    """The chat's summary, the report's chapter and its hash, with a note of the wrong kind."""
    from services import chat_tools
    from services.reports.evidence import collect_evidence, evidence_hash

    def read(**payload):
        project = {"currency": "EUR", "project_post_tax_irr": 0.2, **payload}
        case = {"sections": {"project": {"payload": project}}}
        kw = dict(study_report=None, eh_report=None, worksheet=None)
        evidence = collect_evidence(
            **kw, template_ledger={"ledger": []}, ic_report=case
        )
        return chat_tools._ic_summary({}, case), evidence_hash(evidence)

    plain = read()
    assert "irrs_with_a_note" not in plain[0]
    for odd in ("a text", ["x"], {"project_post_tax": 3}):
        assert read(irr_notes=odd) == plain
    said, _ = read(irr_notes={"project_post_tax": "why"})
    assert said["irrs_with_a_note"]["project_post_tax_irr"]["note"] == "why"


def test_a_note_makes_no_report_an_older_study():
    """The note says what the case's figures already say, so a report from before it still fits its study."""
    from services.reports.evidence import collect_evidence, evidence_hash

    def read(**payload):
        project = {"currency": "EUR", "project_post_tax_irr": 0.2, **payload}
        case = {"sections": {"project": {"payload": project}}}
        kw = dict(study_report=None, eh_report=None, worksheet=None)
        return collect_evidence(**kw, template_ledger={"ledger": []}, ic_report=case)

    said = "Investment case, project IRR after tax: why"
    plain, noted = read(), read(irr_notes={"project_post_tax": "why"})
    assert said in noted.required_disclosures and said not in plain.required_disclosures
    assert evidence_hash(noted) == evidence_hash(plain)
    assert evidence_hash(read(project_post_tax_irr=0.3)) != evidence_hash(plain)


def test_explaining_the_cash_flow_says_the_note_beside_the_irr():
    from services.chat_tools import _ic_equity_attribution

    payload = {
        "years": [2030, 2031],
        "cash": {"equity_post_tax": [-1.0, 1.2]},
        "equity_post_tax_irr": 0.2,
    }
    report = {"sections": {"project": {"payload": payload}}, "cashflow_lines": []}
    assert "equity_post_tax_irr_note" not in _ic_equity_attribution(report, 0.1, 5)
    payload["irr_notes"] = {"equity_post_tax": "why"}
    out = _ic_equity_attribution(report, 0.1, 5)
    assert out["equity_post_tax_irr_note"] == "why"


@pytest.mark.parametrize(
    "left, said", [(0.043, "4.3 % instead of 10.8 %"), (None, "none instead of 10.8 %")]
)
def test_the_figures_alone_for_a_list(left, said):
    from services.finance.irr_note import figures, flag

    found = {
        "first_payment_share": 0.03,
        "irr_without_early_income": left,
        "large_later": True,
    }
    flags = ["other", flag("project_post_tax", found)]
    metrics = {"project_post_tax_irr": 0.108}
    assert figures(flags, metrics, "project_post_tax") == said
    assert figures(flags, metrics, "equity_post_tax") is None


def test_the_lcoes_reason_points_to_no_irr_with_a_note():
    import types

    from services.finance import added_energy as A
    from services.finance.irr_note import flag
    from services.finance.report import _lcoe_reason

    found = {
        "first_payment_share": 0.03,
        "irr_without_early_income": None,
        "large_later": True,
    }
    marked = flag("project_post_tax", found)

    def reason(code, *flags, npv=1.0):
        m = {"project_post_tax_irr": 0.1, "project_post_tax_npv": npv}
        flags = [f"{A.NOT_ESTABLISHED}{code}", *flags]
        return _lcoe_reason(types.SimpleNamespace(flags=flags, metrics=m))

    # Every reason that names the IRR is changed, so a new one with other words fails here.
    for code, words in A.WORDS.items():
        said = reason(f"{code}:x", marked)
        assert "IRR" not in said and "IRR" not in reason(f"{code}:x", marked, npv=None)
        assert ("NPV" in said) is ("NPV" in words)
        assert "NPV" not in reason(f"{code}:x", marked, npv=None)
        assert reason(f"{code}:x") == A.not_established_words(
            [f"{A.NOT_ESTABLISHED}{code}:x"]
        )
    assert reason(A.COST_NOT_ADDED, marked).endswith("to divide. Use the NPV instead")
    assert reason(A.COST_NOT_ADDED, marked, npv=None).endswith("added cost to divide")
    assert (
        _lcoe_reason(
            types.SimpleNamespace(flags=[marked], metrics={"project_post_tax_irr": 0.1})
        )
        is None
    )
