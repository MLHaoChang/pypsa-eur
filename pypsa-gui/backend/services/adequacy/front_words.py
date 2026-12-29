"""
The cost, reliability and CO2 front in the panel's words, for chat (DC review
01a): `describe_front` behind get_multi_objective_front and `apply_words` behind
apply_front_point's refusals.

The strings below are copies of `frontend/src/pages/results/front/frontModel.ts`
and `tests/test_front_chat_tools.py` pins each to that file, so the panel and
the assistant name a point the same way (Guided/Expert/chat parity).
"""

from __future__ import annotations

import math
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from services.adequacy.front import _CURRENCY_SYMBOL
from services.adequacy.ram_inputs import mw_note_field
from services.adequacy.solve_basis import reason_text

# frontModel.ts copies (pinned by tests/test_front_chat_tools.py).
OUT_OF_DATE_TEXT = (
    "Out of date: the inputs changed after the last run. Run again to see the figures."
)
CORRECTED_FRONT_TEXT = (
    "Out of date: an app update corrected the reliability calculation after the "
    "study ran. Run the study again to refresh."
)


def corrected_text(cause: str | None) -> str:
    """``CORRECTED_FRONT_TEXT`` with the study's own cause (``engine_revision.cause_text``)."""
    if not cause:
        return CORRECTED_FRONT_TEXT
    return f"Out of date: a{cause[1:]} Run the study again to refresh."


SOURCE_WORDS = {"front": "Front study", "eh_study": "Energy Hub study"}
NOT_READ = "not read"
FAIL_INFEASIBLE = "No design meets this level"
FAIL_ERROR = "This point could not be solved"
FAIL_OTHER = "This point did not solve"
ON_FRONT = "on the front"
NOT_JUDGED = "not judged"
DOMINATED_BY = "dominated by "
LEVEL_ENS = "ENS target (per 10,000 of demand)"
LEVEL_MARGIN = "Reserve margin (%)"
APPLY_REVISION = "The network changed while you were choosing, so nothing was applied."
APPLY_EDITED = (
    "The network was edited after this study, so nothing was applied. "
    "Run the study again to use one of its designs."
)
APPLY_BUSY = "Another study or solve is running, so nothing was applied."
APPLY_MISMATCH = "This design does not match the network's extendable assets, so nothing was applied."
# Chat only (the panel applies the row it shows, so it never needs these).
APPLY_NOT_FRONT = (
    "Only a design from the front study can be used; the Energy Hub study's "
    "designs were sized on its own copy of the network, so nothing was applied."
)
APPLY_ROW_CHANGED = (
    "The front changed after this design was read, so nothing was applied. "
    "Read the front again and confirm the design it shows now."
)

_NO_DATA = {
    "front": "no front study has run in this session: start one with run_multi_objective_front",
    "eh_study": "the last Energy Hub study ran no front stage (or one is running)",
    None: (
        "no front has been computed: start one with run_multi_objective_front, "
        "or run the Energy Hub study with its front stage"
    ),
}


def _sig(v: float) -> str:
    """As frontModel's `sig`: whole numbers from 100 up, else 3 significant digits."""
    if abs(v) < 1e-9:
        v = 0.0
    # Intl rounds the double's exact decimal value half away from zero
    # ("halfExpand"); Python's round() and "g" would round half to even.
    d = Decimal(v)
    if abs(v) >= 100:
        return f"{int(d.quantize(Decimal(1), rounding=ROUND_HALF_UP)):,}"
    if v == 0:
        return "0"
    q = d.quantize(Decimal(1).scaleb(d.adjusted() - 2), rounding=ROUND_HALF_UP)
    return format(q.normalize(), "f")


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and math.isfinite(v) else None


def _label(i: int) -> str:
    return f"#{i + 1}"


def _failure(p: dict) -> str:
    s = str(p.get("status") or "")
    if "infeasible" in s:
        return FAIL_INFEASIBLE
    if s == "error":
        return FAIL_ERROR
    return FAIL_OTHER


def _built(caps: dict | None, units: dict | None) -> list[str]:
    """Each built asset as "name: size unit" (frontModel's `builtAssets`); a
    size that cannot be read says "not read", never zero or a guessed unit."""
    out = []
    for key, v in (caps or {}).items():
        unit = (units or {}).get(key)
        x = _num(v)
        size = NOT_READ if x is None else (f"{_sig(x)} {unit}" if unit else _sig(x))
        out.append(f"{':'.join(str(key).split(':')[1:])}: {size}")
    return out


def _verdict(ok: bool, on_front, dominated_by: list[str]) -> str:
    if not ok or on_front is None:
        return NOT_JUDGED
    if on_front:
        return ON_FRONT
    return DOMINATED_BY + ", ".join(dominated_by)


def _headers(res: dict) -> dict:
    """As frontModel's `frontUnits`, plus the cost unit the panel's scale carries."""
    pts = res.get("points") or []
    per_horizon = any(
        (p.get("mc") or {}).get("time_basis") == "hours_per_horizon" for p in pts
    )
    per = " per modelled horizon" if per_horizon else "/yr"
    mc = res.get("reliability_basis") != "lp_ens"
    cur = res.get("currency") or "EUR"
    rel_unit = f"MWh{per}" if mc else "MWh"
    return {
        "level": LEVEL_ENS if res.get("lever") == "ens_cap" else LEVEL_MARGIN,
        "reliability": f"EUE ({rel_unit})"
        if mc
        else f"ENS in the dispatch model ({rel_unit})",
        "lole": f"h{per}",
        # frontModel's costScale unit, in the engine's currency symbols.
        "cost": f"{_CURRENCY_SYMBOL.get(cur, cur)}/yr",
        "co2": "t/yr",
    }


def front_rows(record: dict) -> list[dict]:
    """As frontModel's `frontRows` and `frontWords`."""
    res = record.get("result") or {}
    mc = res.get("reliability_basis") != "lp_ens"
    chosen = (record.get("applied") or {}).get("index")
    rows = []
    for i, p in enumerate(res.get("points") or []):
        v = p.get("point") or None
        m = p.get("mc") or {}
        ok = p.get("status") == "ok" and bool(v)
        v = v or {}
        level = _num(p.get("level"))
        if level is not None and p.get("lever") != "ens_cap":
            level *= 100
        cap = _num(p.get("co2_cap_t_per_yr"))
        on_front = p.get("on_front") if ok else None
        dominated = [_label(j) for j in (p.get("dominated_by") or [])]
        rows.append(
            {
                "index": i,
                "label": _label(i),
                "ok": ok,
                "failure": None if ok else _failure(p),
                "level": NOT_READ if level is None else _sig(level),
                "co2_cap": "none" if cap is None else _sig(cap),
                # The case currency (ISO), as the panel labels cost (costScale).
                "currency": res.get("currency") or "EUR",
                "cost": _num(v.get("total_eur_per_yr")),
                "cost_reason": reason_text(v.get("cost_reason")),
                "capex": _num(v.get("capex_eur_per_yr")),
                "opex": _num(v.get("opex_eur_per_yr")),
                "battery_wear": _num(v.get("battery_wear_eur_per_yr")),
                "reliability": _num(m.get("eue_mwh") if mc else v.get("lp_ens_mwh")),
                "reliability_ci": m.get("eue_ci") if mc else None,
                "lole": _num(m.get("lole_hours")),
                "lole_ci": m.get("lole_ci"),
                "co2": _num(v.get("co2_t_per_yr")),
                "verdict": _verdict(ok, on_front, dominated),
                "chosen": chosen == i,
                "built": _built(v.get("capacities"), v.get("capacity_units"))
                if ok
                else [],
            }
        )
    return rows


def _notices(res: dict) -> list[str]:
    """As frontModel's `frontNotices`."""
    out = []
    d = res.get("degenerate") or {}
    if d.get("text"):
        out.append(d["text"])
    for a in (d.get("axes") or {}).values():
        if isinstance(a, dict) and a.get("text"):
            out.append(a["text"])
    if note := reason_text(res.get("cost_note")):
        out.append(note)
    for k in ("reliability_basis_note", "range_note", "warning", "efficiency_note"):
        if res.get(k):
            out.append(res[k])
    return out


def no_data(source: str | None) -> dict:
    """The answer when no front of that source has been computed."""
    return {
        "status": "no_data",
        "source": source,
        "message": _NO_DATA.get(source, _NO_DATA[None]),
    }


def describe_front(record: dict, source: str, network_revision: int) -> dict:
    """One front record (GET /api/results/front or /eh_front) in the panel's
    words, with the revision an apply must quote."""
    res = record.get("result") or {}
    applied = record.get("applied")
    note = record.get("out_of_date_note")
    out = {
        "status": record.get("status"),
        "source": source,
        "source_words": SOURCE_WORDS.get(source, source),
        "applicable": source == "front" and record.get("applicable", True) is not False,
        "out_of_date": corrected_text(record.get("corrected_since_text"))
        if record.get("corrected_since_study") is True
        else f"Out of date: {note}"
        if note
        else OUT_OF_DATE_TEXT
        if record.get("edited_since_study") is True
        else None,
        "error": record.get("error"),
        "headers": _headers(res),
        "rows": front_rows(record),
        "notices": _notices(res),
        "degenerate": (res.get("degenerate") or {}).get("all") is True,
        "aborted": bool(res.get("aborted")),
        "applied": None
        if not applied
        else {
            "label": _label(applied["index"]),
            "network_revision": applied.get("network_revision"),
        },
        "network_revision": network_revision,
    }
    if record.get("status") == "running" and record.get("plan"):
        out["plan"] = record["plan"]
    # DC chain 72 PR 2d: the note the run saw when it started (a disclosure;
    # a record made with no windows stored has no key).
    out.update(mw_note_field(res.get("maintenance_note")))
    return out


# What an apply card binds: the row as the read showed it (GK A F2).
BOUND_FIELDS = ("level", "co2_cap", "cost", "currency", "built")


def bound_row_changed(row: dict | None, bound: dict) -> list[str]:
    """The bound fields on which the row read now differs from what the card
    showed (every field when the row is gone or did not solve). Cost compares
    to a part in a million: the model copies a float it was given."""
    if row is None or not row.get("ok"):
        return list(BOUND_FIELDS)
    out = []
    for k in BOUND_FIELDS:
        now, was = row.get(k), bound.get(k)
        if k == "cost":
            same = (
                isinstance(was, (int, float))
                and now is not None
                and math.isclose(float(was), now, rel_tol=1e-6, abs_tol=1e-6)
            )
        elif k == "built":
            same = isinstance(was, list) and list(was) == list(now or [])
        else:
            same = was == now
        if not same:
            out.append(k)
    return out


def apply_words(status: int, detail: str) -> str:
    """As frontModel's `applyRefusal`, as one line with the route's own detail."""
    if detail.startswith(APPLY_ROW_CHANGED):
        return ""  # already this module's own sentence
    if status == 409 and detail.startswith("expected network revision"):
        return APPLY_REVISION
    if status == 409 and "changed since the front study" in detail:
        return APPLY_EDITED
    if status == 409:
        return APPLY_BUSY
    if status == 422:
        return APPLY_MISMATCH
    return ""
