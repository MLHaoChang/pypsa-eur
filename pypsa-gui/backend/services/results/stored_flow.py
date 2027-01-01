# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The AC power flow's stored texts, numbers and notes, checked once before anything uses them.

The solver state is stored with a project, so a stored value may have any form. What does not have the form that the
flow writes reads as None: "not recorded", as for a flow from before the field existed.
"""

from __future__ import annotations


#: Longest reason that is shown or stored in a run record.
MAX_REASON = 500
#: Above any count, MW or year; a longer whole number has no use and may not be written.
_MAX_NUMBER = 1e15


def text(value) -> str | None:
    """A text that is not empty and can be written as UTF-8."""
    if not isinstance(value, str) or not value:
        return None
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return None
    return str(value)


def number(value) -> float | int | None:
    """A finite number; a whole number stays one."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not -_MAX_NUMBER <= value <= _MAX_NUMBER:  # false for NaN too
        return None
    return int(value) if isinstance(value, int) else float(value)


def _count(value) -> int | None:
    return value if isinstance(number(value), int) and value >= 0 else None


def reason(value) -> str | None:
    why = text(value)
    return why and why[:MAX_REASON]


def label(value) -> float | int | str | None:
    """An investment period: a whole number, or the text of another label."""
    return number(value) if text(value) is None else text(value)


def rows(value) -> list[dict]:
    """The convergence list as the pages read it: one row for each stored row, so it stays beside the snapshots."""
    if not isinstance(value, list):
        return []
    return [_row(r) if isinstance(r, dict) else _row({}) for r in value]


def _row(r: dict) -> dict:
    return {
        "snapshot": text(r.get("snapshot")),
        "period": label(r.get("period")),
        "ok": _ok(r.get("ok")),
    }


def _ok(value) -> bool | None:
    return value if value is True or value is False else None


def convergence_map(value) -> dict[str, bool | None]:
    if not isinstance(value, dict):
        return {}
    return {k: _ok(v) for k, v in value.items() if text(k) is not None}


#: The form of each list of the notes.
_LISTS = {
    "above_rating": {
        "generator": text,
        "hours": _count,
        "worst_mw": number,
        "limit_mw": number,
    },
    "balancing": {"generator": text, "max_mw": number},
    "without_generator": {"bus": text, "buses": _count, "max_mw": number},
}
#: Null when no snapshot has a solution.
_MAY_BE_NONE = {("without_generator", "max_mw")}


def _record(value, form: dict, may_be_none=()) -> dict | None:
    if not isinstance(value, dict):
        return None
    out = {}
    for key, read in form.items():
        if key not in value:
            return None
        out[key] = read(value[key])
        if out[key] is None and not (key in may_be_none and value[key] is None):
            return None
    return out


def notes(value) -> dict | None:
    """The flow's notes (E2-03, E2-05), whole or not at all."""
    if not isinstance(value, dict):
        return None
    out = {"unserved": None, "no_balance": _count(value.get("no_balance"))}
    if out["no_balance"] is None or "unserved" not in value:
        return None
    if value["unserved"] is not None:
        form = {"hours": _count, "peak_mw": number, "carried_mw": number}
        out["unserved"] = _record(value["unserved"], form)
        if out["unserved"] is None:
            return None
    for name, form in _LISTS.items():
        stored = value.get(name)
        if not isinstance(stored, list):
            return None
        none = [key for where, key in _MAY_BE_NONE if where == name]
        out[name] = [_record(r, form, none) for r in stored]
        if None in out[name]:
            return None
    single = value.get("single_buses")
    if not isinstance(single, list):
        return None
    out["single_buses"] = [text(b) for b in single]
    if None in out["single_buses"]:
        return None
    # E2-21: a flow from before the reactive limits were read has none, and its other notes still hold.
    if "reactive" in value:
        out["reactive"] = _reactive(value["reactive"])
    # STAGED-AC-1: only a flow that ran per investment period names them.
    for row, stored in zip(out["without_generator"], value["without_generator"]):
        if "period" in stored:
            row["period"] = label(stored["period"])
            if row["period"] is None:
                return None
    if "periods" in value:
        out["periods"] = _periods(value["periods"])
        if out["periods"] is None:
            return None
    return out


_SLACK = {"bus": text, "generator": text, "max_mw": number, "max_mvar": number}


def _periods(value) -> list | None:
    """Per investment period: why it was not calculated, and what balanced each part of the grid."""
    if not isinstance(value, list):
        return None
    out = []
    for one in value:
        if not isinstance(one, dict) or not isinstance(one.get("slacks"), list):
            return None
        period, refused = label(one.get("period")), one.get("refused")
        if period is None or (refused is not None and reason(refused) is None):
            return None
        slacks = [_record(s, _SLACK, ("max_mw", "max_mvar")) for s in one["slacks"]]
        if None in slacks:
            return None
        for row, stored in zip(slacks, one["slacks"]):
            # None: the flow wrote no figure, so it is not known
            row["over_size"] = (
                stored.get("over_size")
                if stored.get("over_size") in (True, False)
                else None
            )
        out.append(
            {"period": period, "refused": refused and reason(refused), "slacks": slacks}
        )
    return out


_REACTIVE = {"bus": text, "hours": _count, "limit_mvar": number, "side": text}


def _reactive_rows(rows, form: dict) -> list | None:
    out = [_record(r, form) for r in rows]
    if None in out:
        return None
    for row, stored in zip(out, rows):
        names = stored.get("generators")
        row["generators"] = [text(g) for g in names] if isinstance(names, list) else []
        if (
            not row["generators"]
            or None in row["generators"]
            or row["side"] not in ("max", "min")
        ):
            return None
    return out


def _reactive(value) -> dict | None:
    if not isinstance(value, dict) or not all(
        isinstance(value.get(k), list) for k in ("beyond", "at_limit", "not_stated")
    ):
        return None
    beyond = _reactive_rows(value["beyond"], {**_REACTIVE, "worst_mvar": number})
    at_limit = _reactive_rows(
        value["at_limit"], {**_REACTIVE, "worst_pu": number, "set_pu": number}
    )
    names = [text(g) for g in value["not_stated"]]
    unsettled = _count(value.get("unsettled"))
    if beyond is None or at_limit is None or unsettled is None or None in names:
        return None
    for row, stored in zip(beyond, value["beyond"]):
        row["balances"] = stored.get("balances") is True
    return {
        "beyond": beyond,
        "at_limit": at_limit,
        "unsettled": unsettled,
        "not_stated": names,
    }


#: Where a load's Mvar came from (`gridspine.ingest.load_pf`), and whether its row then has a power factor for certain.
_SOURCES = {"project": False, "load": True, "campus file": True, "assumed": True}


def _optional(value, read, may_be_none=True):
    """``value`` read, None only where None is stored; else a ValueError."""
    out = read(value)
    if out is None and not (may_be_none and value is None):
        raise ValueError
    return out


def _pf(value) -> float | None:
    out = number(value)
    return out if out is not None and 0 < abs(out) <= 1 else None


def _load_row(r) -> dict:
    source = _optional(r["source"], text, False)
    # next to no MW beside its Mvar: the table is written with ten digits, so the number became 0
    pf = None if number(r["pf"]) == 0 else r["pf"]
    out = {
        "load": _optional(r["load"], text, False),
        "source": source,
        "pf": _optional(pf, _pf, not _SOURCES[source]),
        "pf_campus_file": _optional(r["pf_campus_file"], _pf),
        "kind": reason(_optional(r["kind"], text)),
    }
    if "pf_load" in r:  # both came later
        out["pf_load"] = _optional(r["pf_load"], _pf)
    if "component" in r:  # a Link that draws power; a load's row has none
        if r["component"] != "Link":
            raise ValueError
        out["component"] = "Link"
    if "file_zero" in r:
        out["file_zero"] = _optional(r["file_zero"], _ok, False)
    return out


def load_table(value) -> dict | None:
    """What the flow recorded of its loads' reactive demand (`load_reactive.applied`), whole or not at all."""
    if not isinstance(value, dict):
        return None
    try:
        rows, links = value["rows"], value["links"]
        if not isinstance(rows, list) or not isinstance(links, list):
            return None
        return {
            "rows": [_load_row(r) for r in rows],
            "error": reason(_optional(value["error"], text)),
            "campus_file": _optional(value["campus_file"], _ok, False),
            "links": [_optional(x, text, False) for x in links],
            "links_counted": value.get("links_counted") is True,
            # came later: the names whose number in the campus file was not used, as a load and a Link share them
            "shared_names": [
                _optional(x, text, False) for x in value.get("shared_names", [])
            ],
        }
    except (KeyError, TypeError, ValueError):
        return None


def campus_pf(value) -> dict | None:
    """The power factors the flow would have taken without the campus file, whole or not at all."""
    if not isinstance(value, dict) or not isinstance(value.get("without"), dict):
        return None
    without = {k: _pf(v) for k, v in value["without"].items() if text(k) is not None}
    if (
        _ok(value.get("readable")) is None
        or len(without) != len(value["without"])
        or None in without.values()
    ):
        return None
    return {"readable": value["readable"], "without": without}


def names(value: list[str]) -> list[str]:
    """Names from a stored table as an answer holds them, each cut to `MAX_REASON`."""
    return [x[:MAX_REASON] for x in value]
