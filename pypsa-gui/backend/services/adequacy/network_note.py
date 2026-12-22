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
must-stay-on feeders (``critical_feeders``). ``None`` is a result stored
before the scope was: only the first sentence is known to be true of it.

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
KEYS = (SCOPE_KEY, TEXT_KEY, SHORT_KEY)

_LIMITS = (
    "hours lost because a line, cable or transformer overloads, or a voltage "
    "leaves its limits, are not counted."
)
NO_LOAD_FLOW = f"No load flow is run for the outages, so {_LIMITS}"
#: The line under the Guided verdict; the full text is in its Details.
SHORT = (
    "Internal cables and transformers are not checked for overload during outages."
)
#: The class B/C sweep is a full re-solve per outage: the branch limits hold.
SWEEP = (
    "Each outage is solved again with the power limits of the links, lines and "
    "transformers. Voltages and reactive power are not checked."
)
#: The reliability-block diagram's rows: its transformers and feeders do fail.
DIAGRAM = (
    "Only outages of the parts in the reliability diagram are counted. No load "
    f"flow is run, so {_LIMITS}"
)
NO_BRANCH_OUTAGES = {"grid": [0, 0], "feeders": [0, 0]}


def _get(row: Any, key: str) -> Any:
    return row.get(key) if isinstance(row, dict) else getattr(row, key, None)


def run_scope(link_models, common_mode=(), feeders=()) -> dict:
    """The scope of one run. ``link_models``: ``eh_stages.ImportLinkModel``
    rows or their payload dicts; a Link that supplies nothing (``islanded``,
    ``excluded``) is no grid connection here. ``common_mode``: the events the
    run drew, which take their Link down whatever its own model is.
    ``feeders``: the rows the run counted, by ``critical_feeders``' models."""
    live = {
        str(_get(m, "name")): _get(m, "model")
        for m in link_models
        if _get(m, "model") not in ("islanded", "excluded")
    }
    hit = {
        str(e.get("link"))
        for e in common_mode
        if e.get("applied") and float(e.get("rate") or 0.0) > 0.0
    }
    out = [k for k, model in live.items() if model == "sampled_unit" or k in hit]
    models: dict[str, set] = {}
    for r in feeders:
        models.setdefault(str(r["name"]), set()).add(r["model"])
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
    # A payload without the rows predates the feeders: nothing is known of them.
    if "critical_feeders" not in payload:
        return None
    return scope_of_fleet(
        payload.get("fleet_scope"), payload.get("critical_feeders") or []
    )


def _included(kind_one: str, kind_all: str, kind_some: str, pair) -> str | None:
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
        return {**record, TEXT_KEY: SWEEP} if record.get("rows") else record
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
    text = fmea_text(scope_of_fleet(class_a.get("fleet_scope")), classes)
    return {**payload, TEXT_KEY: text} if text else payload


def fmea_text(scope: dict | None, classes) -> str | None:
    """The FMEA table's text: class A rows come from the screening, class B
    and C rows from the sweep; None with neither."""
    parts = []
    if "A" in classes:
        parts.append(f"Screening rows: {full_text(scope)}")
    if {"B", "C"} & set(classes):
        parts.append(f"Link outage rows: {SWEEP}")
    return " ".join(parts) or None


def text_of(payload: dict | None) -> str | None:
    """The text a served payload carries, on itself or on its ``result``."""
    if not isinstance(payload, dict):
        return None
    result = payload.get("result")
    inner = result.get(TEXT_KEY) if isinstance(result, dict) else None
    return inner or payload.get(TEXT_KEY)


def take(payload: dict | None) -> str | None:
    """Remove this module's keys from a payload copy the caller owns (and
    from its ``result``) and return the text. The report collector's: what it
    hashes is then what it was before this module."""
    text = text_of(payload)
    for block in (payload, (payload or {}).get("result")):
        if isinstance(block, dict):
            for key in KEYS:
                block.pop(key, None)
    return text
