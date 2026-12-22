# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
What a reliability result says about the site's internal network
(RELIABILITY-NETWORK-1, step 1): no load flow is run for the outages, so an
overload or a voltage outside its limits costs no hour. The words are UX's.

One builder, ``full_text``, for the panels, the reports and the chat. It is
worded from a fact about the run, the **scope**:

    {"grid": [sampled, total], "feeders": [counted, total]}

``grid`` counts the import Links that supply the site, ``feeders`` the
must-stay-on feeders (``critical_feeders``). ``None``, for either one or for
the whole scope, is a result stored before that fact was: nothing is said of
it, and no sentence that would read as "not included".

The text is added when a result is READ (``serve``), so a stored result gets
it too. The reports show it outside the evidence hash, so a stored report
stays current (MASTER-FIXTURE-IMMUTABLE-1).
"""

from __future__ import annotations

from typing import Any

from services.adequacy.critical_feeders import COMPOSED, SAMPLED

SCOPE_KEY = "network_scope"
TEXT_KEY = "network_note"
SHORT_KEY = "network_note_short"
#: The FMEA table's text where the table shows class letters, not words.
CLASS_KEY = "network_note_by_class"
#: The FMECA's text where the diagram is not beside it: a sheet, a report.
WORKSHEET_KEY = "network_note_worksheet"
#: What a link-outage sweep held to its power limits (``limited_kinds``).
KINDS_KEY = "network_limited_kinds"
_TEXTS = (TEXT_KEY, SHORT_KEY, CLASS_KEY, WORKSHEET_KEY)
KEYS = (SCOPE_KEY, KINDS_KEY, *_TEXTS)

_LIMITS = (
    "hours lost because a line, cable or transformer overloads, or a voltage "
    "leaves its limits, are not counted."
)
NO_LOAD_FLOW = f"No load flow is run for the outages, so {_LIMITS}"
#: The line under the Guided verdict; the full text is in its Details.
SHORT = "Internal cables and transformers are not checked for overload during outages."
#: The reliability-block diagram's transformers and feeders do fail.
_PARTS = (
    "Only outages of the parts {where} are counted. No load flow is run, so " + _LIMITS
)
DIAGRAM = _PARTS.format(where="shown in the reliability diagram")
FMECA = _PARTS.format(where="listed in this FMECA")
NO_BRANCH_OUTAGES = {"grid": [0, 0], "feeders": [0, 0]}


def limited_kinds(n) -> list[str]:
    """The kinds of connection ``n`` has, whose power limits a re-solve holds."""
    kinds = ("links", "lines", "transformers")
    return [k for k in kinds if len(getattr(n, k).index)]


def sweep_text(kinds, classes) -> str:
    """The class B/C sweep's text: a full re-solve per outage, so the branch
    limits hold. ``kinds``: ``limited_kinds`` of the network it solved; a
    sweep saved without them names no limits."""
    outage, scenario = "B" in classes, "C" in classes
    what = (
        "outage and stress scenario"
        if outage and scenario
        else ("stress scenario" if scenario else "outage")
    )
    limits = ""
    if kinds:
        *most, last = kinds
        named = f"{', '.join(most)} and {last}" if most else last
        limits = f" with the power limits of the {named}"
    return (
        f"Each {what} is solved again{limits}. "
        "Voltages and reactive power are not checked."
    )


def _get(row: Any, key: str) -> Any:
    return row.get(key) if isinstance(row, dict) else getattr(row, key, None)


def run_scope(link_models, common_mode=(), feeders=()) -> dict:
    """The scope of one run. ``link_models``: ``eh_stages.ImportLinkModel``
    rows or their payload dicts; a Link that supplies nothing (``islanded``,
    ``excluded``) is no grid connection here. ``common_mode``: the events the
    run drew, which take their Link down whatever its own model is.
    ``feeders``: the rows the run counted, by ``critical_feeders``' models.
    A Link without capacity supplies nothing either, and a part whose rate is
    0 is never drawn out."""
    live = {
        str(_get(m, "name")): _get(m, "model") if _get(m, "q") != 0 else None
        for m in link_models
        if _get(m, "model") not in ("islanded", "excluded")
        and _get(m, "cap_mw_max") != 0
    }
    hit = {
        str(e.get("link"))
        for e in common_mode
        if e.get("applied") and float(e.get("rate") or 0.0) > 0.0
    }
    out = [k for k, model in live.items() if model == "sampled_unit" or k in hit]
    models: dict[str, set] = {}
    for r in feeders:
        models.setdefault(str(r["name"]), set()).add(
            r["model"] if r.get("q") != 0 else None
        )
    counted = [k for k, m in models.items() if m <= {COMPOSED, SAMPLED}]
    return {"grid": [len(out), len(live)], "feeders": [len(counted), len(models)]}


def scope_of_inputs(inputs) -> dict:
    """The scope a run on ``inputs`` stores. ``assemble_fleet`` leaves the
    field unset on a network with no supplying Link: no branch outage is drawn."""
    return inputs.network_scope or NO_BRANCH_OUTAGES


def scope_of_fleet(fleet_scope: dict | None, feeders=()) -> dict | None:
    """``run_scope`` of a stored ``fleet_scope`` payload; None when it was
    saved before the import Links' models were (a hub side without them)."""
    if not isinstance(fleet_scope, dict):
        return None
    models = fleet_scope.get("import_link_models")
    if models is None and fleet_scope.get("mode") != "whole_network":
        return None
    return run_scope(models or [], fleet_scope.get("import_common_mode") or [], feeders)


def _certification_scope(payload: dict) -> dict | None:
    # A payload without the rows predates the feeders: sentence 1 only (UX).
    if "critical_feeders" not in payload:
        return None
    feeders = payload["critical_feeders"] or []
    return scope_of_fleet(payload.get("fleet_scope"), feeders) or {
        **run_scope([], feeders=feeders),
        "grid": None,
    }


def _included(kind_one: str, kind_all: str, kind_some: str, pair) -> str | None:
    if pair is None:
        return None
    n, total = (int(x) for x in pair)
    if n <= 0:
        return None
    if n < total:
        return f"Outages of {n} of the {total} {kind_some} are included."
    return kind_one if n == 1 else kind_all


def full_text(scope: dict | None) -> str:
    """The sentences for a run with this scope, in their one order."""
    if scope is None:
        return NO_LOAD_FLOW
    grid = "Outages of the grid connection are included."
    included = [
        _included(grid, grid, "grid connections", scope["grid"]),
        _included(
            "Outages of the feeder to a must-stay-on load are included.",
            "Outages of the feeders to must-stay-on loads are included.",
            "feeders to must-stay-on loads",
            scope["feeders"],
        ),
    ]
    said = [s for s in included if s]
    if scope["grid"] is None or scope["feeders"] is None:
        return " ".join([NO_LOAD_FLOW, *said])
    last = (
        "Outages of other lines, cables and transformers are not counted."
        if said
        else "Outages of lines, cables and transformers are not counted."
    )
    return " ".join([NO_LOAD_FLOW, *said, last])


def _front_scope(result: dict) -> tuple[bool, dict | None]:
    """``(any point sampled, scope)``: a connection counts as covered only as
    far as it is at every sampled point."""
    mcs = [p["mc"] for p in result.get("points") or [] if p.get("mc")]
    scopes = [m.get(SCOPE_KEY) for m in mcs]
    if not mcs or any(s is None for s in scopes):
        return bool(mcs), None
    return True, min(scopes, key=lambda s: (s["grid"][0], -s["grid"][1]))


def _with_text(payload: dict, scope: dict | None) -> dict:
    return {**payload, TEXT_KEY: full_text(scope)}


def serve(kind: str, record: dict) -> dict:
    """``record`` as its GET route serves it, with the text beside the result
    it is about; unchanged while there is no result. Never writes into the
    stored record: a copy at every level it changes."""
    if kind == "copt":
        return _with_text(record, NO_BRANCH_OUTAGES)
    if kind == "fmea_sweep":
        classes = {
            # A row that did not solve has no failure mode; its id says which
            # sweep it is from. One without its profiles was not solved at all.
            (r.get("failure_mode") or {}).get("failure_class")
            or ("C" if str(r.get("id")).startswith("scenario:") else "B")
            for r in record.get("rows") or []
            if r.get("status") != "profiles_incomplete"
        }
        if not classes:
            return record
        return {**record, TEXT_KEY: sweep_text(record.get(KINDS_KEY), classes)}
    if kind in ("coupling_loop", "margin_loop"):
        if not record.get("iterations"):
            return record
        return _with_text(record, record.get(SCOPE_KEY))
    result = record.get("result")
    if not isinstance(result, dict):
        return record
    if kind == "front":
        sampled, scope = _front_scope(result)
        if not sampled:
            return record
    else:
        scope = result.get(SCOPE_KEY)
    return {**record, "result": _with_text(result, scope)}


def serve_report(body: dict) -> dict:
    """An exported reference design with the text on its certification payload
    (full and short) and on its FMEA payload; a copy, the input unchanged."""
    sections = body.get("sections") if isinstance(body, dict) else None
    if not isinstance(sections, dict):
        return body
    out = dict(sections)
    cert = sections.get("certification")
    if isinstance(cert, dict) and isinstance(cert.get("payload"), dict):
        payload = cert["payload"]
        if payload.get("mc_lole_h") is not None:
            out["certification"] = {
                **cert,
                "payload": {
                    **_with_text(payload, _certification_scope(payload)),
                    SHORT_KEY: SHORT,
                },
            }
    fmea = sections.get("fmea_top")
    if isinstance(fmea, dict) and isinstance(fmea.get("payload"), dict):
        out["fmea_top"] = {**fmea, "payload": serve_fmea_top(fmea["payload"])}
    return {**body, "sections": out}


def serve_fmea_top(payload: dict) -> dict:
    """The study's FMEA payload with the text for the row classes it lists:
    class A sits in its own block, the sweep's rows in ``rows``."""
    class_a = payload.get("class_a")
    class_a = class_a if isinstance(class_a, dict) else {}
    classes = {"A"} if class_a.get("rows") else set()
    if payload.get("rows"):
        classes.add("B")
    return {
        **payload,
        **fmea_texts(
            scope_of_fleet(class_a.get("fleet_scope")), classes, payload.get(KINDS_KEY)
        ),
    }


#: What the FMEA table calls each class where it uses words.
_CLASS_WORDS = {"A": "Generator outage", "B": "Link outage", "C": "stress scenario"}


def fmea_texts(scope: dict | None, classes, kinds=None) -> dict:
    """The FMEA table's text: class A rows come from the screening, class B
    and C rows from the sweep; class D is the user's own and gets none. Under
    ``TEXT_KEY`` it names the rows in words, under ``CLASS_KEY`` by letter.
    No key with none of the three."""
    swept = [c for c in ("B", "C") if c in classes]
    groups = [(["A"], full_text(scope))] if "A" in classes else []
    if swept:
        groups.append((swept, sweep_text(kinds, swept)))
    if not groups:
        return {}

    def words(cs):
        text = " and ".join(_CLASS_WORDS[c] for c in cs)
        return text[0].upper() + text[1:]

    return {
        TEXT_KEY: " ".join(f"{words(cs)} rows: {t}" for cs, t in groups),
        CLASS_KEY: " ".join(f"Class {' and '.join(cs)} rows: {t}" for cs, t in groups),
    }


def text_of(payload: dict | None) -> str | None:
    """The text a served payload carries, on itself or on its ``result``."""
    if not isinstance(payload, dict):
        return None
    result = payload.get("result")
    inner = result.get(TEXT_KEY) if isinstance(result, dict) else None
    return inner or payload.get(TEXT_KEY)


def without_text(value: Any) -> Any:
    """A served payload without the texts at any level, the facts they are
    worded from kept: what a run's evidence stores. A new object."""
    if isinstance(value, dict):
        return {k: without_text(v) for k, v in value.items() if k not in _TEXTS}
    if isinstance(value, list):
        return [without_text(v) for v in value]
    return value


def take(payload: dict | None) -> str | None:
    """Remove this module's keys from a payload copy the caller owns (and
    from its ``result``) and return the text. The report collector's: what it
    hashes is then what it was before this module."""
    # The report's FMEA table shows class letters.
    text = (payload or {}).get(CLASS_KEY) or text_of(payload)
    for block in (payload, (payload or {}).get("result")):
        if isinstance(block, dict):
            for key in KEYS:
                block.pop(key, None)
    return text
