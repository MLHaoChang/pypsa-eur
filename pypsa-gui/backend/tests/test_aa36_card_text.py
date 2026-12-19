"""Assistant-assurance 36: the checked answer's text shows rounded figures, IRRs as a
percent, money in the app's notation, words instead of raw ids and no "; " chains.
Display only: facts, blocks and receipts keep the exact value; a stored answer
replays with the text it was saved with (GK B (81) G1-G8, UX (39) 1-4)."""

# ruff: noqa: F811 -- imported shared fixtures.
import hashlib
import json
import locale
import math
import pathlib
import re
import time

import pytest

from harness import answer_numbers as N
from harness import calculations
from services import assurance_records as records
from services.finance import metrics
from services.reports import chapters
from tests.assurance_acceptance.support import approval, public_text
from tests.test_answer_assurance import checked  # noqa: F401
from tests.test_assurance_metrics import NumericalProvider
from tests.test_copt_assurance import classical, published as copt_published  # noqa: F401
from tests.test_investment_assurance import PROJECT, PROJECT_NPV, hand, published, store
from tests.test_investment_assurance import project  # noqa: F401
from tests.test_workflow_tools import baseline  # noqa: F401

NBSP = " "
MASTER = (
    pathlib.Path(__file__).parent
    / "fixtures"
    / "aa36"
    / "investment-case-3-master.json"
)
HAND = {
    "equity_npv": 4.132231404958677,
    "project_npv": PROJECT_NPV,
    "equity_irr": 0.13066238629180748,
    "project_irr": metrics.irr(PROJECT)[0],
}


@pytest.fixture(autouse=True)
def private_store(tmp_path, monkeypatch):
    monkeypatch.setenv("PYPSAGUI_APP_DATA_DIR", str(tmp_path / "appdata"))
    monkeypatch.setenv(
        "PYPSA_GUI_ANSWER_ASSURANCE_PROFILES", "investment-case/1,copt-screening/1"
    )


# ── The formatter ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "value, shown",
    [
        (1.6800000000000002, "1.68"),
        (58.800000000000004, "58.8"),
        (4.132231404958667, "4.132"),
        (16.84544950667037, "16.85"),
        (0.28, "0.28"),
        (0.000123456, "0.0001235"),
        (1234567.8, "1,234,568"),
        (1234567, "1,234,567"),
        (2030, "2,030"),
        (12.5, "12.5"),
        (0.0, "0"),
        (-0.0, "0"),
        (-16.84544950667037, "-16.85"),
        (100, "100"),
        (999.96, "999.96"),
    ],
)
def test_a_quantity_has_four_significant_figures(value, shown):
    assert N.quantity(value) == shown


@pytest.mark.parametrize(
    "value, limit",
    [
        (0.99996, 1),
        (1.00004, 1),
        (-0.99996, -1),
        (-1.00004, -1),
        (99.996, 100),
        (100.004, 100),
        (999.9996, 1000),
        (1000.4, 1000),
        (0.50001, 0.5),
        (2_000_000.3, 2_000_000),
    ],
)
def test_a_rounded_figure_never_reads_equal_to_a_round_limit_or_crosses_it(
    value, limit
):
    """GK B G3 (GK A2 (6) #1879 B3): the side of the limit survives the rounding, both directions."""
    shown = N.quantity(value)
    printed = float(shown.replace(",", ""))
    assert printed != limit and (printed < limit) == (value < limit), shown


@pytest.mark.parametrize("value", [None, math.nan, math.inf, -math.inf, True, "1.0"])
def test_a_missing_or_non_finite_figure_is_not_available(value):
    for shown in (
        N.quantity(value),
        N.percent(value),
        N.money(value, "EUR"),
        N.unit_price(value, "EUR"),
        N.figure(value, "MWh"),
        N.figure(value, "fraction/year"),
    ):
        assert shown == "not available"


@pytest.mark.parametrize(
    "unit, value, shown",
    [
        ("fraction/year", 0.13066238629180748, "13.07 %"),
        ("/yr (0.01 = 1 %)", 0.1125084030192954, "11.25 %"),
        ("/yr (0.01 = 1 %)", -0.032, "-3.2 %"),
        ("USD", 4.132231404958667, f"${NBSP}4.13"),
        ("EUR", -4_600_000.0, f"-€{NBSP}4.6{NBSP}m"),
        ("EUR", 350_000.0, f"€{NBSP}350{NBSP}k"),
        ("EUR", -0.001, f"-€{NBSP}0.001"),
        ("CHF", 900.0, f"CHF{NBSP}900"),
        ("EUR/year", 350_000.0, f"€{NBSP}350{NBSP}k/yr"),
        ("EUR/MWh", 43.21, f"€{NBSP}43.2/MWh"),
        ("USD/MWh", -1150.4, f"-${NBSP}1,150/MWh"),
        ("USD/MWh", 1000.0, f"${NBSP}1,000/MWh"),
        ("USD/MWh", 999.0, f"${NBSP}999/MWh"),
        ("EUR/tCO2", 85.0, f"€{NBSP}85/tCO2"),
        ("%", 99.996, "99.996 %"),
        ("h", 1.6800000000000002, "1.68 h"),
        ("MWh", 58.800000000000004, "58.8 MWh"),
        ("(scale 0 to 1)", 0.28, "0.28 (scale 0 to 1)"),
        ("rows", 3, "3 rows"),
    ],
)
def test_a_fact_is_shown_by_its_unit(unit, value, shown):
    assert N.figure(value, unit) == shown


def test_only_a_currency_unit_is_shown_as_money():
    """Every unit a profile defines: money notation for a currency (EUR in the static definitions;
    the investment profiles put the report's code in at run time), plain figure + unit otherwise."""
    units = {
        calculations.definition(m, p)["unit"]
        for p, ms in calculations.PROFILES.items()
        for m in ms
    }
    assert "MVA" in units
    for unit in units:
        shown = N.figure(8.0, unit)
        assert shown.startswith(f"€{NBSP}") == unit.startswith("EUR"), (unit, shown)


@pytest.mark.parametrize(
    "start, end, shown",
    [
        ("2026-01-01T00:00:00", "2026-01-01T02:00:00", "1 Jan 2026, 00:00–02:00"),
        (
            "2026-01-01 00:00:00",
            "2026-01-02 01:00:00",
            "1 Jan 2026, 00:00 – 2 Jan 2026, 01:00",
        ),
        ("2026-12-31T23:00:00.", "2026-12-31T23:00:00.", "31 Dec 2026, 23:00–23:00"),
        (2030, 2055, "2030 to 2055"),
        ("2030", "the end", "2030 to the end"),
        (
            "2026-13-01T00:00:00",
            "2026-13-01T02:00:00",
            "2026-13-01T00:00:00 to 2026-13-01T02:00:00",
        ),
        (
            "2026-00-01T00:00:00",
            "2026-00-01T02:00:00",
            "2026-00-01T00:00:00 to 2026-00-01T02:00:00",
        ),
        (
            "2026-01-32T00:00:00",
            "2026-01-32T02:00:00",
            "2026-01-32T00:00:00 to 2026-01-32T02:00:00",
        ),
        (
            "2026-01-01T24:00:00",
            "2026-01-01T25:00:00",
            "2026-01-01T24:00:00 to 2026-01-01T25:00:00",
        ),
    ],
)
def test_the_window_reads_as_the_results_source_line(start, end, shown):
    """UX (39) NOT OK (3): readableTime.ts readableWindow's words, no seconds."""
    assert N.window(start, end) == shown


def test_money_is_the_apps_notation():
    """UX (39) 1: the backend twin of utils/money.ts, pinned by the shared cases."""
    cases = json.loads(
        (
            pathlib.Path(__file__).parents[2] / "frontend/src/utils/money.cases.json"
        ).read_text()
    )
    for value, shown in cases["cases"]:
        assert N.money(value, cases["currency"]) == shown.replace(" ", NBSP)
        assert N.money(-value, cases["currency"]) == "-" + shown.replace(" ", NBSP)
        assert chapters.fmt_eur_short(value) == shown.replace(" ", NBSP)


def test_separators_do_not_follow_the_locale(monkeypatch):
    """GK B G7: "," thousands and "." decimals under any locale the machine has."""
    expected = [
        N.quantity(1234567.8),
        N.quantity(4.132231404958667),
        N.percent(0.13066238629180748),
    ]
    assert expected == ["1,234,568", "4.132", "13.07 %"]
    names = [
        n
        for n in (
            "de_DE.UTF-8",
            "de_DE.utf8",
            "fr_FR.UTF-8",
            "fr_FR.utf8",
            "C.UTF-8",
            "C",
        )
        if _sets(n)
    ]
    assert names
    original = locale.setlocale(locale.LC_ALL)
    try:
        for name in names:
            locale.setlocale(locale.LC_ALL, name)
            assert [
                N.quantity(1234567.8),
                N.quantity(4.132231404958667),
                N.percent(0.13066238629180748),
            ] == expected, name
        # A comma-decimal convention reported by the C library does not reach the text either.
        monkeypatch.setattr(
            locale, "localeconv", lambda: {"decimal_point": ",", "thousands_sep": "."}
        )
        assert N.quantity(1234567.8) == expected[0]
    finally:
        # The process locale decides how every later test's open() decodes; put it back as found.
        locale.setlocale(locale.LC_ALL, original)


def _sets(name):
    original = locale.setlocale(locale.LC_ALL)
    try:
        locale.setlocale(locale.LC_ALL, name)
        return True
    except locale.Error:
        return False
    finally:
        locale.setlocale(locale.LC_ALL, original)


@pytest.mark.parametrize(
    "n, shown",
    [(0, "0 loads"), (1, "1 load"), (2, "2 loads")],
)
def test_a_count_agrees_with_its_noun(n, shown):
    """AA 53 (UX 41 (1)): "1 load", never "1 loads"."""
    assert N.noun(n, "load") == shown
    assert N.noun(1, "branch", "branches") == "1 branch"
    assert N.noun(2, "branch", "branches") == "2 branches"


# ── The built text ───────────────────────────────────────────────────────────

# The profiles whose whole card text is clean (UX (39) 3). AA 53 extends this list, one family per slice.
CLEAN_PROFILES = (
    "investment-case/1",
    "investment-case/2",
    "investment-case/3",
    "investment-lcoe/1",
    "investment-lcoe/2",
    "copt-screening/1",
    "copt-screening/2",
    # AA 53 PR2: emissions, system cost, price; branch and AC branch.
    "generator-emissions/1",
    "network-emissions/1",
    "system-cost-breakdown/1",
    "bus-price/1",
    "branch-loading/1",
    "network-loading/1",
    "ac-branch-loading/1",
    # AA 53 PR1: carrier, curtailment, renewable share; lost load, balance, losses.
    "carrier-energy/1",
    "curtailment/1",
    "renewable-share/1",
    "lost-load/1",
    "energy-balance/1",
    "branch-losses/1",
    # AA 53 PR3: storage, cycles, store dispatch, link flow, capacity, site import, readiness, time to power.
    "storage-unit-dispatch/1",
    "storage-cycles/1",
    "store-dispatch/1",
    "link-flow/1",
    "capacity/1",
    "site-import/1",
    "grid-readiness/1",
    "time-to-power/1",
)
INVESTMENT = [p for p in CLEAN_PROFILES if p.startswith("investment-case/")]
COPT = [p for p in CLEAN_PROFILES if p.startswith("copt-screening/")]

RAW = re.compile(r"[a-z]+_[a-z_]+|[a-z-]+/\d")  # engine keys and profile ids


def _clean(text):
    """UX (39) 3: no "; " chain, no nested brackets, no raw id or engine key, no float noise."""
    assert "; " not in text, [line for line in text.splitlines() if "; " in line]
    assert not re.search(r"\([^()]*\(", text), text
    assert not RAW.search(text), RAW.search(text)
    assert not re.search(r"\d\.\d{5,}", text), text
    assert "Network network" not in text


def _ask(checked, ctx, values, profile):
    scope = {
        "version": 1,
        "profile": profile,
        "project_id": ctx.project_uuid,
        "entity_id": "network",
        "retain": False,
    }
    return checked.run(
        NumericalProvider(values), message="Check it.", checked_scope=scope
    )


def _blocks(checked, frames):
    response = checked.client.get("/api/chat/answers/" + approval(frames)["answer_id"])
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("profile", INVESTMENT)
def test_the_investment_text(project, checked, profile):
    store(project, hand)
    values = published(project, HAND, profile)
    frames = _ask(checked, project, values, profile)
    text = public_text(frames)
    _clean(text)
    lines = text.splitlines()
    assert lines[0] == "The network. Requested time steps (2030 to 2055)."
    assert (
        "Cost of equity, for the equity: 10 %. WACC, for the project: 7 %. Both as the report records them."
        in lines
    )
    # G2: a year is never a quantity.
    assert (
        "Discounting is end-of-year. 2030, the financial close, is undiscounted."
        in lines
    )
    assert (
        "The LCOE is checked as a question of its own, from the series the report retains."
        in lines
    )
    assert any(line.endswith(f": ${NBSP}4.13.") for line in lines)
    assert any(line.endswith(f": ${NBSP}16.8.") for line in lines)
    assert any(line.endswith(": 13.07 %.") for line in lines)
    assert any(line.endswith(": 11.25 %.") for line in lines)
    # G5: the checked values stay exact; only the text rounds.
    answer = _blocks(checked, frames)
    assert {b["metric"]: b["value"] for b in answer["blocks"]} == values
    assert answer["text"] == text
    assert (
        approval(frames)["receipt"]["content_sha256"]
        == hashlib.sha256(text.encode()).hexdigest()
    )


@pytest.mark.parametrize("profile", CLEAN_PROFILES)
def test_the_disclosure_is_clean(profile):
    _clean(calculations.disclosure({"profile": profile}))


@pytest.mark.parametrize("profile", COPT)
def test_the_copt_text(classical, checked, profile, monkeypatch):
    values = copt_published(
        classical,
        {"screening_lole": 1.68, "screening_eue": 58.8, "screening_lolp_max": 0.28},
    )
    frames = _ask(checked, classical, values, profile)
    text = public_text(frames)
    _clean(text)
    assert "analytic" not in text and "screening by convolution" in text.lower()
    # UX (39) NOT OK 1-2; /1's own labels keep "LOLE"/"EUE" (frozen, AA-V1-CHANGE-1), so the
    # fact lines are left out of the acronym check.
    prose = "\n".join(line for line in text.splitlines() if "(COPT): " not in line)
    for engine_word in ("LP proxy", "solve", "LOLE", "EUE"):
        assert engine_word not in prose, engine_word
    lines = text.splitlines()
    assert lines[0] == "The network. Requested time steps (1 Jan 2026, 00:00–01:00)."
    assert (
        "2 two-state units convolved on a 1 MW grid. An hour whose available capacity equals the residual load is not a loss."
        in lines
    )
    assert any(line.endswith(": 1.68 h.") for line in lines)
    assert any(line.endswith(": 58.8 MWh.") for line in lines)
    assert {
        b["metric"]: b["value"] for b in _blocks(checked, frames)["blocks"]
    } == values


# ── G1: a record saved by master's code replays unchanged ───────────────────


def test_a_record_stored_by_masters_code_replays_with_its_own_text(project, checked):
    """The fixture is master's investment-case/3 answer and evidence records, unsealed (captured at
    7fdb5ac1 by running this module's investment ask). The owner and project ids are this run's;
    the expiry is reset; every other byte is master's. Stored text is served as stored, never re-rendered.
    The stored report is master's too: its cash, rates and headlines are the evidence's captured raw,
    verbatim, never recomputed on this host (a recompute is host-dependent before
    .scratch/finance-engine/03, and differs in the last bits from master's after it)."""
    captured = json.loads(MASTER.read_text())
    (master_raw,) = [
        r["raw"] for r in captured["records"].values() if r["record_kind"] == "evidence"
    ]

    def as_master_stored(payload):
        hand(payload)
        payload["cash"].update(master_raw["cash"])
        payload.update(master_raw["rates"])
        payload.update(master_raw["headlines"])

    seeded = store(project, as_master_stored)
    _keyed_under_the_first_dispatch_recipe(project)
    assert (
        seeded["project_post_tax_irr"] == 0.11250840301929513
    )  # master's bits, not a recompute
    published(project, HAND, "investment-case/3")
    raw = json.dumps(captured["records"])
    raw = raw.replace(captured["owner_id"], records.actor_id()).replace(
        captured["project_id"], project.project_uuid
    )
    for record_id, record in json.loads(raw).items():
        record["expires_at"] = (
            time.time() + 3600
        )  # retention runs from now, not from the capture
        records.save(record, record_id)
    old_text = captured["records"][captured["answer_id"]]["text"]
    assert "10.0000%" in old_text  # master's wording, kept
    response = checked.client.get("/api/chat/answers/" + captured["answer_id"])
    if response.status_code != 200:
        raise AssertionError(
            f"{response.text} | {_why_evidence_refused(project, captured)}"
        )
    answer = response.json()
    assert answer["text"] == old_text
    assert (
        answer["receipt"]["content_sha256"]
        == hashlib.sha256(old_text.encode()).hexdigest()
    )
    assert {b["metric"]: b["value"] for b in answer["blocks"]} == {
        b["metric"]: b["value"]
        for b in captured["records"][captured["answer_id"]]["blocks"]
    }


@pytest.mark.parametrize(
    "currency", ["EUR", "USD", "GBP", "SEK", "CHF", "THB", "RUB", "IDR", "VND"]
)
def test_every_currency_the_finance_model_accepts_prints_as_money(currency):
    """GK B: finance takes any three-capital code; the flat and the per-unit figure agree."""
    symbol = {"EUR": "\u20ac", "USD": "$", "GBP": "\u00a3"}.get(currency, currency)
    flat, per = N.figure(1234.0, currency), N.figure(12.0, f"{currency}/MWh")
    assert flat.startswith(symbol + "\u00a0") and not flat.endswith(f" {currency}"), (
        flat
    )
    assert per.startswith(symbol + "\u00a0") and per.endswith("/MWh"), per
    assert N.figure(12.0, f"{currency}/year").endswith("/yr")


@pytest.mark.parametrize("unit", ["MVA", "MVA/h"])
def test_a_physical_unit_of_three_capitals_is_never_money(unit):
    assert N.figure(8.0, unit) == f"8 {unit}"


def _keyed_under_the_first_dispatch_recipe(ctx):
    """Master keyed the stored report on the dispatch digest's first recipe (the tables' bytes), so its
    report records that digest and its assumptions hash is the key under it, as a report a user stored
    before the newest recipe holds (dispatch-digest-save-roundtrip 01). The key is then read the way
    every staleness read reads it: the stored report's digest kept while the solve still gives it."""
    from routers.results import _result_df
    from services.dispatch_status import DIGEST_RECIPES, _digest
    from tests.test_investment_assurance import current_hash

    rep = ctx.solver_state["investment_case_report"]
    payload = rep["sections"]["project"]["payload"]
    provenance = payload.get("provenance") or {}
    payload["provenance"] = provenance
    inputs = provenance.get("inputs") or {}
    provenance["inputs"] = inputs
    inputs["dispatch"] = _digest(ctx.network, _result_df, DIGEST_RECIPES[-1])
    rep["assumptions_hash"] = current_hash()


def _why_evidence_refused(project, captured):
    """For a CI log: which of the evidence's re-derivation checks moved (the assertion stays as strict
    as it is; this only reads, after the refusal)."""
    from services.pypsa_service import PyPSAService

    out = []
    owner = records.actor_id()
    try:
        ctx = PyPSAService.get_active_context()
        out.append(
            f"active_project={ctx.project_uuid} test_project={project.project_uuid}"
        )
        for rid, rec in captured["records"].items():
            if rec["record_kind"] != "evidence":
                continue
            stored = records.load(owner, rid, "evidence")
            fresh = records._scoped_read(ctx, stored["request_scope"], owner)
            now = records.digest(fresh)
            out.append(
                f"source_sha256 stored={stored['source_sha256'][:12]} now={now[:12]}"
            )
            moved = [
                f"{key}: stored={stored['raw'].get(key)!r} now={fresh.get(key)!r}"
                for key in sorted(set(stored["raw"]) | set(fresh))
                if stored["raw"].get(key) != fresh.get(key)
            ]
            out.append(f"raw_differs={moved[:6]}")
            facts, slots = calculations.scoped_calculate(fresh, stored["request_scope"])
            out.append(
                f"facts_differ={facts != stored['facts']} slots_differ={slots != stored['slots']}"
            )
    except Exception as error:  # noqa: BLE001
        out.append(f"diagnostic_error={error!r}")
    return "; ".join(out)
