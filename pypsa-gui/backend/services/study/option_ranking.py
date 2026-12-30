# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Report variants "top N by NPV" and "greatest IRR" (business-case 19, K9 / C4).

Pure selection over the decision study's per-option rows (the report's
``question`` section options for the NPV, each option's stored case KPIs for
the IRR). Nothing is recomputed, so the figures equal the compare view.

Order: the ranked figure descending, the other figure descending, then
``option_id``. An option without the ranked figure is not ranked: it is named,
with the reason, and listed after the ranked ones. Options that share the
ranked figure share a rank.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from models.study import DecisionReport, InvestmentCase
from services.study.render_html import num, pct

TOP_NPV = "top_npv"
GREATEST_IRR = "greatest_irr"
PER_PARTICIPANT = "per_participant"
VARIANTS = (TOP_NPV, GREATEST_IRR, PER_PARTICIPANT)
DEFAULT_N = 3
MAX_N = 10
SECTION_ID = "option_ranking"

NO_IRR_REASON = "no IRR: the cash flows never turn positive"
NO_NPV_REASON = "no NPV: the study has no figure for this option"


class VariantError(ValueError):
    """A refused variant request: ``kind`` is the error_kind, ``message`` the words."""

    def __init__(self, kind: str, message: str, status: int = 422):
        super().__init__(message)
        self.kind, self.message, self.status = kind, message, status


@dataclass(frozen=True)
class Row:
    option_id: str
    label: str
    npv: float | None
    irr: float | None
    reason: str | None
    rank: int | None  # None: not ranked
    irr_reason: str | None = None


@dataclass(frozen=True)
class Ranking:
    variant: str
    n: int | None
    rule: str
    rows: list[Row]
    unranked: list[Row] = field(default_factory=list)
    study_id: str | None = None
    money: str = "EUR"  # the compare view's money unit, e.g. "EUR 2020"

    def meta(self) -> dict:
        return {"variant": self.variant, "n": self.n, "study_id": self.study_id}


def check_request(
    variant: str | None, n: int | None, participant: str | None = None
) -> None:
    """422 for an unknown variant, a stray ``n`` or ``participant``, an ``n`` outside 1..10
    or a per-participant request without its participant."""
    if variant is None:
        if n is not None:
            raise VariantError(
                "report_variant_invalid", "n goes with the variant top_npv only."
            )
        if participant is not None:
            raise VariantError(
                "report_variant_invalid",
                "participant goes with the variant per_participant only.",
            )
        return
    if variant not in VARIANTS:
        raise VariantError(
            "report_variant_invalid", f"Unknown report variant: {variant}."
        )
    if variant == PER_PARTICIPANT:
        if n is not None:
            raise VariantError(
                "report_variant_invalid", "n goes with the variant top_npv only."
            )
        if not (participant or "").strip():
            raise VariantError(
                "report_variant_invalid",
                "Choose which participant the report is for.",
            )
        return
    if participant is not None:
        raise VariantError(
            "report_variant_invalid",
            "participant goes with the variant per_participant only.",
        )
    if variant == GREATEST_IRR and n is not None:
        raise VariantError(
            "report_variant_invalid", "n goes with the variant top_npv only."
        )
    if variant == TOP_NPV and n is not None and not 1 <= n <= MAX_N:
        raise VariantError(
            "report_variant_invalid", f"n must be between 1 and {MAX_N}."
        )


def _finite(x) -> float | None:
    return float(x) if isinstance(x, (int, float)) and math.isfinite(x) else None


def _plain(reason: str | None) -> str | None:
    """The source's reason when it is a sentence; a code such as ``irr_undefined`` is not."""
    return reason if reason and " " in reason.strip() else None


def option_figures(
    report: DecisionReport, cases: dict[str, InvestmentCase]
) -> list[dict]:
    """Per option: id, label, NPV and IRR as the compare view shows them."""
    out = []
    question = report.sections.get("question")
    for o in ((question.payload or {}).get("options") or []) if question else []:
        case = cases.get(o["option_id"])
        k = case.kpis if case is not None else None
        irr = _finite(k.irr) if k is not None else None
        out.append(
            {
                "option_id": o["option_id"],
                "label": o["label"],
                "npv": _finite(o.get("option_npv")),
                "irr": irr,
                "irr_reason": _plain(
                    k.unavailable.get("irr") if k is not None else None
                ),
            }
        )
    return out


def _names(figures: list[dict]) -> list[str]:
    """The label alone, with the id only where labels clash (one rule for table and refusal)."""
    labels = [f["label"] for f in figures]
    return [
        f"{f['label']} ({f['option_id']})"
        if labels.count(f["label"]) > 1
        else f["label"]
        for f in figures
    ]


def rank(figures: list[dict], variant: str, n: int | None = None) -> Ranking:
    check_request(variant, n)
    ranked_key, other = ("npv", "irr") if variant == TOP_NPV else ("irr", "npv")
    have = [f for f in figures if f[ranked_key] is not None]
    lacking = sorted(
        (f for f in figures if f[ranked_key] is None), key=lambda f: f["option_id"]
    )
    if len(have) < 2:
        names = ", ".join(_names(lacking)) or "none"
        raise VariantError(
            "report_variant_too_few_options",
            f"Fewer than 2 options have an {ranked_key.upper()} to rank. Left out: {names}.",
        )
    have.sort(
        key=lambda f: (
            -f[ranked_key],
            -(f[other] if f[other] is not None else -math.inf),
            f["option_id"],
        )
    )
    limit = (n if n is not None else DEFAULT_N) if variant == TOP_NPV else 1
    rows: list[Row] = []
    rank_no, prev = 0, None
    for i, f in enumerate(have):
        if f[ranked_key] != prev:
            rank_no, prev = i + 1, f[ranked_key]
        if rank_no > limit:
            break
        rows.append(
            Row(
                f["option_id"],
                f["label"],
                f["npv"],
                f["irr"],
                None,
                rank_no,
                f["irr_reason"] or NO_IRR_REASON,
            )
        )
    reason = NO_NPV_REASON if ranked_key == "npv" else NO_IRR_REASON
    unranked = [
        Row(
            f["option_id"],
            f["label"],
            f["npv"],
            f["irr"],
            f["irr_reason"] or reason if ranked_key == "irr" else reason,
            None,
            f["irr_reason"] or NO_IRR_REASON,
        )
        for f in lacking
    ]
    return Ranking(
        variant,
        n if variant == TOP_NPV else None,
        _rule(variant, limit, len(have), bool(unranked), len(rows) > limit),
        rows,
        unranked,
    )


def _rule(
    variant: str, limit: int, available: int, has_unranked: bool, tied: bool = False
) -> str:
    what = "NPV" if variant == TOP_NPV else "IRR"
    text = (
        f"Ranks the options by {what}, highest first. From the decision study's "
        "option results."
    )
    if variant == GREATEST_IRR:
        text += " The report shows the option with the greatest IRR."
    elif available <= limit:
        text += f" Shows all {available} options."
    else:
        text += f" The report shows the top {limit}."
    if tied:
        text += " Options that tie on a rank are all shown."
    if has_unranked:
        text += f" Options without an {what} are listed last and not ranked."
    return text


def _cells(x: Row) -> tuple[str, str]:
    """NPV and IRR as the compare view formats them; a missing figure is "—" with its reason."""
    return (
        num(x.npv) if x.npv is not None else f"— ({NO_NPV_REASON})",
        pct(x.irr) if x.irr is not None else f"— ({x.irr_reason or NO_IRR_REASON})",
    )


def table_rows(r: Ranking) -> list[list[str]]:
    """Rows as the docx table shows them: rank, option, NPV, IRR."""
    everyone = [*r.rows, *r.unranked]
    labels = [x.label for x in everyone]

    def name(x: Row) -> str:  # the label alone, with the id only where labels clash
        return f"{x.label} ({x.option_id})" if labels.count(x.label) > 1 else x.label

    return [
        [str(x.rank) if x.rank is not None else "—", name(x), *_cells(x)]
        for x in everyone
    ]


# ── 19b: one report per participant (K9 / C4) ─────────────────────────────

PARTICIPANT_SECTION_ID = "participant_view"
NO_CASH_REASON = "its yearly cash is not established in the stored investment case"
_OWNER_VIEW = "The owner's view is the project NPV: use the standard report or the Top N by NPV report"


@dataclass(frozen=True)
class ParticipantView:
    """One declared participant as the stored investment-case report states it."""

    participant: str  # the declared id
    name: str
    role: str
    currency: str  # the declared currency
    money: str  # the case's currency, the unit of every figure
    npv: float | None
    reason: str | None  # why there is no NPV, in words
    basis: str
    years: list[int]
    cash: list[float] | None  # the party's own cash per year; None: not established
    cash_note: str | None
    rule: str
    incremental: bool = False  # the NPV is of the change against the counterfactual
    study_id: None = None

    def meta(self) -> dict:
        return {
            "variant": PER_PARTICIPANT,
            "n": None,
            "study_id": None,
            "participant": self.participant,
        }


_MD_LOOKALIKE = str.maketrans({"*": "∗", "`": "ʼ", "[": "(", "]": ")"})


def _md_text(text: str) -> str:
    """A name inside a report paragraph (the inline markdown subset: `code`, **bold**,
    *italic*, [link](url)): its markers become look-alikes so it never renders as markup.
    Headings and captions are plain text and keep the name as declared."""
    return text.translate(_MD_LOOKALIKE)


def role_words(role: str | None) -> str:
    """A role as the participants designer shows it (``network_operator`` → network operator)."""
    return (role or "").replace("_", " ")


def _ic_payload(report: dict | None, section: str) -> dict:
    sections = (report or {}).get("sections") or {}
    return ((sections.get(section) or {}).get("payload")) or {}


def _same(a, b) -> bool:
    return str(a).strip().casefold() == str(b).strip().casefold()


def _declared(report: dict | None) -> dict[str, dict]:
    out = {}
    for d in _ic_payload(report, "participants").get("declared_participants") or []:
        if isinstance(d, dict) and d.get("id"):
            out[str(d["id"])] = d
    return out


def _shown(d: dict | None, pid: str) -> tuple[str, str]:
    """(name, role words): a participant with no name is shown by its role, never its id."""
    role = role_words((d or {}).get("role"))
    return (str((d or {}).get("name") or "").strip() or role or pid), role


def participants_offered(report: dict | None) -> list[dict]:
    """The parties the stored case has a ``party_npv`` row for, as the Reports dialog lists
    them; none for a single-owner case or no case."""
    payload = _ic_payload(report, "participants")
    if payload.get("structure") != "multi_party":
        return []
    declared = _declared(report)
    out = []
    for row in payload.get("party_npv") or []:
        if not isinstance(row, dict):
            continue
        pid = str(row.get("participant") or "")
        if not pid:
            continue
        key = next((k for k in declared if _same(k, pid)), pid)
        d = declared.get(key)
        out.append(
            {
                "id": pid,
                "name": _shown(d, pid)[0],
                "role": str((d or {}).get("role") or ""),
            }
        )
    return out


def _party_cash(
    payload: dict, pid: str, n: int
) -> tuple[list[float] | None, str | None]:
    """The party's own cash per year: the owner's cash with it, negated, joined by name to the
    counterparty key (as ``_party_npv`` joins). None with a reason when a year or the whole
    counterparty is not established; never zeros."""
    by_cp = payload.get("operating_cash_by_counterparty") or {}
    keys = [k for k in by_cp if _same(k, pid)]
    missing = {str(k) for k in payload.get("counterparties_not_established") or []}
    if not keys or any(_same(k, pid) for k in missing):
        return None, NO_CASH_REASON
    series = [by_cp[k] for k in keys]
    if any(s is None or len(s) != n or any(v is None for v in s) for s in series):
        return None, NO_CASH_REASON
    return [-sum(float(s[i]) for s in series) for i in range(n)], None


def participant_view(
    report: dict | None, participant: str, declared_now=()
) -> ParticipantView:
    """The view of ``participant`` from the stored investment-case report (a ``model_dump``).
    Raises ``VariantError`` for the owner, a single-owner case, a party the stored case does
    not know (``declared_now``: the ids declared today, or {id: name}, to tell "predates" from
    "unknown" and to say the party by its name)."""
    from services.results_workbook.party_scenarios import _NO_REASON_WORDS, _REASONS

    payload = _ic_payload(report, "participants")
    if "structure" not in payload:
        raise VariantError(
            "report_variant_invalid",
            "The stored investment case was run before participant views existed. "
            "Run the investment case again to report on a participant.",
        )
    if payload.get("structure") != "multi_party":
        raise VariantError(
            "report_variant_invalid",
            "This case has a single owner, so there is no other participant to report on. "
            f"{_OWNER_VIEW}.",
        )
    declared = _declared(report)
    if _same(participant, payload.get("owner") or ""):
        raise VariantError(
            "report_variant_invalid",
            f"“{_shown(declared.get(next((k for k in declared if _same(k, participant)), participant)), participant)[0]}”"
            f" is the owner of the case. {_OWNER_VIEW}.",
        )
    row = next(
        (
            r
            for r in payload.get("party_npv") or []
            if isinstance(r, dict) and _same(r.get("participant"), participant)
        ),
        None,
    )
    if row is None:
        names = (
            declared_now
            if isinstance(declared_now, dict)
            else {d: d for d in declared_now}
        )
        live = next((k for k in names if _same(k, participant)), None)
        if live is not None:
            raise VariantError(
                "report_variant_invalid",
                f"The stored investment case was run before “{names[live] or live}” was declared. "
                "Run the investment case again to report on this participant.",
            )
        raise VariantError(
            "report_variant_invalid",
            f"No participant “{participant}” in the stored investment case.",
        )
    pid = str(row["participant"])
    d = declared.get(next((k for k in declared if _same(k, pid)), pid))
    name, role = _shown(d, pid)
    years = [int(y) for y in _ic_payload(report, "project").get("years") or []]
    money = str(_ic_payload(report, "project").get("currency") or "EUR")
    npv = _finite(row.get("npv"))
    reason = (
        None
        if npv is not None
        else _REASONS.get(row.get("reason") or "") or _NO_REASON_WORDS
    )
    cash, note = _party_cash(payload, pid, len(years))
    currency = str((d or {}).get("currency") or money)
    incremental = bool(row.get("incremental"))
    rule = (
        f"One participant: {_md_text(name)}"
        + (f" ({_md_text(role)})" if role and role != name else "")
        + ". "
        + str(row.get("basis") or "").strip()
    ).strip()
    if incremental:
        rule += (
            " The NPV is of the change against the counterfactual; the yearly cash is "
            "the cash with the case, not the change."
        )
    if currency != money:
        rule += f" Declared currency {currency}; the figures are in {money} and not converted."
    return ParticipantView(
        participant=pid,
        name=name,
        role=role,
        currency=currency,
        money=money,
        npv=npv,
        reason=reason,
        basis=str(row.get("basis") or ""),
        years=years,
        cash=cash,
        cash_note=note,
        rule=rule,
        incremental=incremental,
    )


def participant_table_rows(v: ParticipantView) -> list[list[str]]:
    """Year and the party's cash that year, formatted as the compare view; none when its
    cash is not established."""
    if v.cash is None:
        return []
    return [[str(y), num(c)] for y, c in zip(v.years, v.cash)]


# ── the scenario bundle's comparison (DC chain 31) ────────────────────────

LOWEST_LIFECYCLE_COST = "lowest_lifecycle_cost"
NO_COST_REASON = "no lifecycle cost: the fork has no current planning record"
#: A cost stored before start-up costs were weighted (E5-06).
START_COSTS_REASON = (
    "no lifecycle cost: the stored one counts each start-up once, not for every "
    "day or week it stands for. Run the planning stage again"
)
PLANNING = "planning"


def _planning_row(state: dict | None) -> dict | None:
    for s in (state or {}).get("stages") or []:
        if s.get("stage") == PLANNING:
            return s
    return None


def _skipped_before_planning(state: dict | None) -> list[str]:
    """Labels of the stages ahead of planning that were recorded ``skipped``
    (no runner yet), in chain order."""
    out = []
    for s in (state or {}).get("stages") or []:
        if s.get("stage") == PLANNING:
            break
        if s.get("status") == "skipped":
            out.append(s.get("label") or s.get("stage"))
    return out


def _judged_on(skipped: list[str]) -> str | None:
    if not skipped:
        return None
    names = (
        skipped[0]
        if len(skipped) == 1
        else ", ".join(skipped[:-1]) + " and " + skipped[-1]
    )
    return f"judged on capacity planning with {names} not run"


def bundle_figures(forks: list[dict]) -> list[dict]:
    """Each fork's lifecycle cost, read from the fork's OWN planning record.

    ``forks`` entries carry ``option_id``, ``label``, ``state`` (the fork's
    ``study_chain.chain_state``) and ``result`` (the table its planning
    record's artefact names, read from the fork's folder, or None). The
    caller passes ``bundle_chain.comparison_state`` as ``state``, so a fork
    that is not open is judged against its saved network (GK A C6). A fork
    whose planning record is missing, not done, out of date, not compared
    (freshness ``unknown``: the network or ledger note says why) or does not
    name that table gets no cost, and its reason says why. ``skipped_stages``
    and ``judged_on`` name the stages ahead of planning that were skipped
    for want of a runner (C7′)."""
    out = []
    for f in forks:
        state = f.get("state") or {}
        row = _planning_row(state)
        cost, reason = None, None
        result = f.get("result")
        if row is None or row.get("status") == "not_run":
            reason = NO_COST_REASON
        elif row.get("status") != "done":
            reason = f"no lifecycle cost: the planning stage is {row['status'].replace('_', ' ')}"
        elif row.get("freshness") != "fresh":
            why = (state.get("network") or {}).get("note") or (
                state.get("ledger") or {}
            ).get("note")
            reason = "no lifecycle cost: the planning record was not compared" + (
                f" ({why})" if why else ""
            )
        else:
            ids = [
                a.get("id") for a in (row.get("record") or {}).get("artefacts") or []
            ]
            if not isinstance(result, dict) or result.get("artefact_id") not in ids:
                reason = "no lifecycle cost: the planning record's table cannot be read"
            else:
                cost = _finite((result.get("lifecycle_cost") or {}).get("total"))
                if cost is None:
                    reason = "no lifecycle cost: the planning table has no total"
                elif (state.get("network") or {}).get("start_costs") and not result.get(
                    "start_costs"
                ):
                    cost, reason = None, START_COSTS_REASON
        skipped = _skipped_before_planning(f.get("state"))
        out.append(
            {
                "option_id": f["option_id"],
                "label": f["label"],
                "cost": cost,
                "reason": reason,
                "skipped_stages": skipped,
                "judged_on": _judged_on(skipped),
            }
        )
    return out


def rank_lifecycle_cost(figures: list[dict]) -> dict:
    """Rank by lifecycle cost, lowest first, with ``rank``'s tie rule (equal
    costs share a rank; ties break on the option id for order only) and its
    too-few refusal. Every fork without a cost is listed after, unranked,
    with its reason; ``judged`` is how many forks were ranked."""
    have = sorted(
        (f for f in figures if f["cost"] is not None),
        key=lambda f: (f["cost"], f["option_id"]),
    )
    lacking = sorted(
        (f for f in figures if f["cost"] is None), key=lambda f: f["option_id"]
    )
    if len(have) < 2:
        names = ", ".join(_names(lacking)) or "none"
        raise VariantError(
            "bundle_too_few_forks",
            f"Fewer than 2 forks have a current lifecycle cost to rank. Left out: {names}.",
        )
    rows, rank_no, prev = [], 0, None
    for i, f in enumerate(have):
        if f["cost"] != prev:
            rank_no, prev = i + 1, f["cost"]
        rows.append({**f, "rank": rank_no})
    rule = (
        "Ranks the forks by lifecycle cost, lowest first. From each fork's own "
        f"planning record. Judged {len(have)} of {len(figures)} forks."
    )
    if lacking:
        rule += (
            " Forks without a current lifecycle cost are listed last and not ranked."
        )
    return {
        "variant": LOWEST_LIFECYCLE_COST,
        "rule": rule,
        "judged": len(have),
        "rows": rows + [{**f, "rank": None} for f in lacking],
    }


# ── the mix comparison (DC chain 21) ──────────────────────────────────────

BEST_MIX = "best_mix"
#: Two figures are equal when they agree to this many significant figures:
#: one rule for cost, availability, CO2 and CFE, transitive (it rounds, so
#: a tie is never a chain of near-ties).
SIG_FIGS = 6
NOT_JUDGED = "availability not judged"
#: A None criterion sorts after every value and is flagged on its row (M8).
NO_CO2 = "CO2 not known"
NO_CFE = "CFE not known"
#: The Pareto flag of a row; it never feeds the rank.
DOMINATED, UNDOMINATED, NOT_COMPARED = "dominated", "undominated", "not_compared"
_FIGURE_KEYS = ("availability", "co2_t_per_yr", "cfe")


def same(a: float, b: float) -> bool:
    """``SIG_FIGS``'s equality, for two finite figures."""
    return _q(a) == _q(b)


def _q(x: float | None) -> float | None:
    if x is None:
        return None
    return float(f"{x:.{SIG_FIGS - 1}e}")


def _is_all_periods_figure(fork: dict, fig: dict) -> bool:
    """A staged fork's availability stored before it was worked out per
    investment period: it counts every period's assets, so it is not shown."""
    from services.study_chain.record import lists_periods

    staged = ((fork.get("state") or {}).get("network") or {}).get("staged")
    return bool(staged) and fig.get("value") is not None and not lists_periods(fig)


def _leaves_out_the_schedule(fork: dict, fig: dict) -> bool:
    """The availability of a fork with one period and a connection schedule,
    stored before it counted the schedule, so it is not shown."""
    from services.study_chain.record import SCHEDULE_KEY

    scheduled = ((fork.get("state") or {}).get("network") or {}).get("scheduled")
    return (
        bool(scheduled) and fig.get("value") is not None and not fig.get(SCHEDULE_KEY)
    )


def _leaves_out_the_limits(fork: dict, fig: dict) -> bool:
    """The same for a fork with a limited connection or feeder (E4-07)."""
    from services.study_chain.record import LIMITS_KEY

    limited = ((fork.get("state") or {}).get("network") or {}).get("limited")
    return bool(limited) and fig.get("value") is not None and not fig.get(LIMITS_KEY)


def mix_figures(forks: list[dict]) -> list[dict]:
    """Each mix fork's cost (``bundle_figures``' rule and reasons) and the
    planned design's availability, CO2 and CFE from the same planning table.
    A fork with no current cost has no figure: they come from that table
    alone. A table without the figures reads ``not recorded``."""
    from services.study_chain import mix as M

    out = []
    for f, row in zip(forks, bundle_figures(forks)):
        figs = (
            ((f.get("result") or {}).get("figures"))
            if row["cost"] is not None
            else None
        )
        got = {}
        for key in _FIGURE_KEYS:
            fig = (figs or {}).get(key) if isinstance(figs, dict) else None
            if row["cost"] is None:
                got[key] = {"value": None, "reason": row["reason"]}
            elif not isinstance(fig, dict):
                got[key] = {"value": None, "reason": M.NOT_RECORDED}
            elif key == "availability" and _is_all_periods_figure(f, fig):
                got[key] = {"value": None, "reason": M.ALL_PERIODS_FIGURE}
            elif key == "availability" and _leaves_out_the_schedule(f, fig):
                got[key] = {"value": None, "reason": M.SCHEDULE_FIGURE}
            elif key == "availability" and _leaves_out_the_limits(f, fig):
                got[key] = {"value": None, "reason": M.LIMITS_FIGURE}
            else:
                v = _finite(fig.get("value"))
                got[key] = {
                    **fig,
                    "value": v,
                    "reason": None
                    if v is not None
                    else (fig.get("reason") or "not recorded"),
                }
        avail = got["availability"]
        meets = avail["value"] is not None and avail.get("meets_target") is True
        # What the mix held, removed ("not built in this mix") or could not
        # class, from the fork's run notes, so the row names them (GK A R4, M1d).
        notes = (f.get("result") or {}).get("notes") or []
        mix_notes = [
            s
            for s in notes
            if isinstance(s, str)
            and (s.startswith("mix ") or M.NOT_BUILT in s or "removed with " in s)
        ]
        out.append(
            {
                **row,
                "mix": f.get("mix"),
                "mix_notes": mix_notes,
                "availability": avail,
                "co2_t_per_yr": got["co2_t_per_yr"],
                "cfe": got["cfe"],
                "meets_target": meets,
                # A period that misses it settles the plan, though another has no diagram.
                "judged_availability": avail.get("meets_target") is False or meets,
            }
        )
    return out


def _v(f: dict, key: str) -> float | None:
    return f[key]["value"]


def _order(f: dict) -> tuple:
    """The tie rule: meeting the target first; then lowest cost; then higher
    availability, lower CO2, higher CFE, each None after any value; then the
    option id, for order only."""
    a, c, e = _q(_v(f, "availability")), _q(_v(f, "co2_t_per_yr")), _q(_v(f, "cfe"))
    return (
        0 if f["meets_target"] else 1,
        _q(f["cost"]),
        a is None,
        -(a or 0.0),
        c is None,
        c or 0.0,
        e is None,
        -(e or 0.0),
    )


def _dominates(a: dict, b: dict) -> bool:
    ge = (
        _q(a["cost"]) <= _q(b["cost"]),
        _q(_v(a, "availability")) >= _q(_v(b, "availability")),
        _q(_v(a, "co2_t_per_yr")) <= _q(_v(b, "co2_t_per_yr")),
        _q(_v(a, "cfe")) >= _q(_v(b, "cfe")),
    )
    gt = (
        _q(a["cost"]) < _q(b["cost"]),
        _q(_v(a, "availability")) > _q(_v(b, "availability")),
        _q(_v(a, "co2_t_per_yr")) < _q(_v(b, "co2_t_per_yr")),
        _q(_v(a, "cfe")) > _q(_v(b, "cfe")),
    )
    return all(ge) and any(gt)


def _flags(f: dict) -> list[str]:
    """A row's flags: availability not judged, and each None criterion (M8)."""
    flags = [] if f["judged_availability"] else [NOT_JUDGED]
    if _v(f, "co2_t_per_yr") is None:
        flags.append(NO_CO2)
    if _v(f, "cfe") is None:
        flags.append(NO_CFE)
    return flags


def _complete(f: dict) -> bool:
    return f["cost"] is not None and all(_v(f, k) is not None for k in _FIGURE_KEYS)


def rank_mixes(figures: list[dict]) -> dict:
    """Rank the mixes by ``_order`` (equal ``_order`` shares a rank), with
    ``rank_lifecycle_cost``'s too-few refusal. The recommended pick is rank 1
    of the mixes that meet the availability target, and none when no mix
    does, said by name. ``pareto`` is computed over the mixes with all four
    figures and never feeds the rank."""
    have = sorted(
        (f for f in figures if f["cost"] is not None),
        key=lambda f: (_order(f), f["option_id"]),
    )
    lacking = sorted(
        (f for f in figures if f["cost"] is None), key=lambda f: f["option_id"]
    )
    if len(have) < 2:
        names = ", ".join(_names(lacking)) or "none"
        raise VariantError(
            "mix_too_few_forks",
            f"Fewer than 2 mixes have a current lifecycle cost to rank. Left out: {names}.",
        )
    complete = [f for f in have if _complete(f)]
    rows, rank_no, prev = [], 0, None
    for i, f in enumerate(have):
        if _order(f) != prev:
            rank_no, prev = i + 1, _order(f)
        if not _complete(f):
            pareto = NOT_COMPARED
        elif any(_dominates(g, f) for g in complete if g is not f):
            pareto = DOMINATED
        else:
            pareto = UNDOMINATED
        rows.append({**f, "rank": rank_no, "pareto": pareto, "flags": _flags(f)})
    meeting = [r for r in rows if r["meets_target"]]
    pick = meeting[0]["option_id"] if meeting else None
    tied = [r for r in meeting[1:] if r["rank"] == meeting[0]["rank"]]
    tie = None
    if tied:
        first, *rest = _names([meeting[0], *tied])
        tie = (
            f"{first} is tied with {', '.join(rest)}; the pick goes to the "
            "first by option id."
        )
    if pick is None:
        missed = [r for r in rows if r["judged_availability"]]
        open_ = [r for r in rows if not r["judged_availability"]]
        no_pick = (
            "No mix is shown to meet the availability target, so none is recommended."
            if open_
            else "No mix meets the availability target, so none is recommended."
        )
        if missed:
            no_pick += f" Not meeting it: {', '.join(_names(missed))}."
        if open_:
            no_pick += f" Not judged: {', '.join(_names(open_))}."
    else:
        no_pick = None
    rule = (
        "Ranks the mixes that meet the availability target first, then by lifecycle "
        "cost, lowest first; equal cost goes to higher availability, then lower CO2, "
        f"then higher CFE. Figures equal to {SIG_FIGS} significant figures are equal. "
        f"From each fork's own planning record. Judged {len(have)} of {len(figures)} mixes."
    )
    if lacking:
        rule += (
            " Mixes without a current lifecycle cost are listed last and not ranked."
        )
    return {
        "variant": BEST_MIX,
        "rule": rule,
        "judged": len(have),
        "recommended": pick,
        "no_pick_reason": no_pick,
        "tie": tie,
        "rows": rows
        + [
            {**f, "rank": None, "pareto": NOT_COMPARED, "flags": [NOT_JUDGED]}
            for f in lacking
        ],
    }
