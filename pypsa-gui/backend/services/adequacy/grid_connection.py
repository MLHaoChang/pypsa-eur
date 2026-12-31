# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""What the network says about the site's grid connection and the batteries behind it (BATTERY-RELIEF-2).

``unknown_causes``: the signs of a connection the app cannot place. ``battery_uses``: each battery's stated automatic
control and how the simulation treats it, in the fixed names of the integrated design's record. ``connection_groups``:
the Links that are one cable or transformer (the ``physical_connection`` column).
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np

from models.process_unit import RELIEF_COLUMNS, RELIEF_RESPONSE_MAX_S
from services.adequacy.battery_relief import ReliefControl

# Why the app cannot tell which connection limits the site.
NO_LINK, NO_OUTAGE_DATA = "no_link", "no_outage_data"
NOT_SEPARATING, CARRIER_ONLY = "not_separating", "carrier_only"
LEFT_OUT = "left_out"

# How a battery is treated, in the words of the integrated design's records (#3098).
HELD, CONTROLLED, OFF_GRID = "held", "controlled", "off_grid"
UNKNOWN, NOT_COUNTED = "connection_unknown", "not_counted"
#: The code of ``OFF_GRID`` where a connection with a capacity brings nothing: no supply feeds it, or it leads to no load
#: (E4-38).
NOT_FED = "connection_not_fed"


@dataclass(frozen=True)
class BatteryUse:
    """One battery's treatment, with the code and the words for why where it does not count for sure. ``missing``: the
    fields an incomplete statement lacks. ``failure_on_demand`` and ``source`` are the counted control's.
    ``component``: its class, so the page can open its form."""

    battery: str
    use: str
    code: str | None = None
    reason: str | None = None
    missing: tuple[str, ...] = ()
    failure_on_demand: float | None = None
    source: str | None = None
    component: str | None = None  # "StorageUnit" | "Store": where its form is

    def as_payload(self) -> dict:
        return {
            k: list(v) if isinstance(v, tuple) else v for k, v in asdict(self).items()
        }


def _text(frame, name, column: str) -> str:
    if column not in frame.columns:
        return ""
    value = frame.at[name, column]
    text = (
        ""
        if value is None or (isinstance(value, float) and math.isnan(value))
        else str(value).strip()
    )
    return (
        ""
        if text.casefold() in ("nan", "none") and column != "relief_control"
        else text
    )


def _number(frame, name, column: str) -> float | None:
    try:
        value = float(frame.at[name, column])
    except (KeyError, TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def connection_groups(n, links) -> dict[str, str]:
    """``{link: text}`` for each of ``links`` that names its cable or transformer."""
    texts = {str(lk): _text(n.links, lk, "physical_connection") for lk in links}
    return {lk: text for lk, text in texts.items() if text}


# ── the connection ─────────────────────────────────────────────────────────


def _has_size(n, links) -> bool:
    """Whether one of ``links`` can carry power in some hour, either way."""
    from services.adequacy.activity import ActivityContext, period_blocks
    from services.adequacy.eh_stages import _series

    ctx = ActivityContext(n, "links", period_blocks(n.snapshots))
    for lk in links:
        cap, series = ctx.capacity_series(lk, n.links.loc[lk])
        pu = np.maximum(
            _series(n, lk, "p_max_pu", 1.0), -_series(n, lk, "p_min_pu", 0.0)
        )
        if np.max((cap if series is None else series) * pu, initial=0.0) > 0.0:
            return True
    return False


def _grid_units(n, buses) -> list[str]:
    """Generators on ``buses`` that stand for the public grid: by their role, or by "grid" as a word of the carrier."""
    from services.adequacy.slack import slack_generator_mask

    gens = n.generators
    if gens.empty:
        return []
    slack = slack_generator_mask(gens)
    out = []
    for g in gens.index:
        if str(gens.at[g, "bus"]) not in buses or bool(slack.get(g, False)):
            continue
        words = re.split(r"[^a-z]+", str(gens.at[g, "carrier"]).casefold())
        if "grid" not in words and _text(gens, g, "eh_role") != "grid_supply":
            continue
        if bool(gens.at[g, "p_nom_extendable"]) or float(gens.at[g, "p_nom"]) > 0.0:
            out.append(str(g))
    return sorted(out)


def _branch_beside(n, links) -> str:
    """The one branch that joins the ends of one of ``links`` directly, beside them; "" when it takes several."""
    ends = [{str(n.links.at[lk, "bus0"]), str(n.links.at[lk, "bus1"])} for lk in links]
    for table in (n.lines, n.transformers, n.links.drop(index=links)):
        for name in table.index:
            if {str(table.at[name, "bus0"]), str(table.at[name, "bus1"])} in ends:
                return str(name)
    return ""


def unknown_causes(n, scope) -> tuple:
    """``((cause, names, beside), ...)``: why the app cannot tell which connection limits the site ``scope`` (a
    ``FleetScope``) certifies; empty when it can, or when nothing hints at a connection (B5). ``beside`` is the one
    branch that joins the two sides as well, or ""."""
    from models.energy_hub import ImportOverlaySpec
    from services.adequacy.archetypes import _poc_buses, select_import_links_with_rule

    if scope.mode == "hub_side":
        # Every other Link separates the sides; with none of a size the site is off the grid.
        left_out = [
            m for m in scope.link_models if m.model == "excluded" and m.cap_mw_max > 0.0
        ]
        known = {
            m.name
            for m in left_out
            if m.source == "asset"
            and _number(n.links, m.name, "mttr_hours") is not None
        }
        no_data = tuple(m.name for m in left_out if m.name not in known)
        other = tuple(m.name for m in left_out if m.name in known)
        return tuple(
            (cause, names, "")
            for cause, names in ((LEFT_OUT, other), (NO_OUTAGE_DATA, no_data))
            if names
        )
    links, rule = list(scope.import_links), "carrier" if scope.import_links else "none"
    named, named_rule = select_import_links_with_rule(
        n, ImportOverlaySpec(import_carriers=[])
    )
    if named:
        links, rule = named, named_rule
    if links:
        if not _has_size(n, links):
            return ()
        if rule == "carrier":
            return ((CARRIER_ONLY, tuple(links), ""),)
        return ((NOT_SEPARATING, tuple(links), _branch_beside(n, links)),)
    signs = [*sorted(_poc_buses(n)), *_grid_units(n, {str(b) for b in n.buses.index})]
    return ((NO_LINK, tuple(signs), ""),) if signs else ()


# ── the batteries ──────────────────────────────────────────────────────────


def _quoted(names) -> str:
    names = list(names)
    shown = [f"“{x}”" for x in names[:5]]
    if len(names) > 5:
        return f"{', '.join(shown)} and {len(names) - 5} more"
    return (
        " and ".join([", ".join(shown[:-1]), shown[-1]])
        if len(shown) > 1
        else "".join(shown)
    )


_MISSING = {
    "relief_failure_on_demand": "the chance that its control fails is not entered",
    "relief_protects": "the connections its control watches are not entered",
    "relief_response_s": "the start time of its control is not entered",
}


def protected_names(value) -> tuple[str, ...]:
    """The connections a control watches: a list, or its JSON text in a saved network. ``()`` for a value that is
    neither, so an unreadable one reads as not entered."""
    if not isinstance(value, (list, tuple)):
        try:
            value = json.loads(value or "[]")
        except (TypeError, ValueError, RecursionError):
            return ()
    if not isinstance(value, (list, tuple)) or not all(
        isinstance(x, str) for x in value
    ):
        return ()
    return tuple(sorted({x.strip() for x in value if x.strip()}))


def protected_text(names) -> str:
    """``names`` as the column stores them: a JSON list, sorted, each name once; "" for none."""
    names = protected_names(list(names))
    return json.dumps(names, ensure_ascii=False) if names else ""


#: Beside a result that keeps the batteries' help without a stated control.
SWEEP_NOTE = "Here the batteries help in every outage, also without a stated control."


def control_tags(n) -> list[tuple[str, Any]]:
    """The stated controls as the fingerprints hash them, per class: only the columns that hold a value, and nothing
    for a network without one."""
    out = []
    for label, frame in (("storage_units", n.storage_units), ("stores", n.stores)):
        held = [
            c
            for c in RELIEF_COLUMNS
            if c in frame.columns and (frame[c].notna() & (frame[c] != "")).any()
        ]
        if held:
            out.append((f"battery-control-{label}/1", frame[held]))
    return out


def check_protected(n, value) -> None:
    """Refuse a name that is no grid connection of ``n`` (B7); any Link will do where the app cannot tell which one
    is. Raises ValueError with the user-facing rule."""
    names = protected_names(value)
    if not names:
        return
    from models.energy_hub import ImportOverlaySpec
    from services.adequacy.archetypes import select_import_links

    known = select_import_links(n, ImportOverlaySpec(import_carriers=[])) or [
        str(x) for x in n.links.index
    ]
    if strange := [x for x in names if x not in known]:
        raise ValueError(
            f"Connections it watches: {_quoted(strange)} {'are no grid connections' if len(strange) > 1 else 'is no grid connection'} of this site."
        )


def rename_protected(n, old: str, new: str) -> None:
    """Follow a Link's new name in the statements that watch it."""
    for frame in (n.storage_units, n.stores):
        if "relief_protects" not in frame.columns:
            continue
        for name in frame.index:
            names = protected_names(_text(frame, name, "relief_protects"))
            if old in names:
                frame.at[name, "relief_protects"] = protected_text(
                    new if x == old else x for x in names
                )


def _statement(
    frame, name, connections, known, groups
) -> tuple[BatteryUse, ReliefControl | None]:
    """The treatment of one battery behind the ``connections`` in use, of all the ``known`` ones, and, for a complete
    statement, its control."""

    def held(code, reason, missing=()):
        return BatteryUse(name, HELD, code, reason, tuple(missing))

    control = _text(frame, name, "relief_control")
    if control == "none":
        return held("no_control", f"“{name}” has no automatic control."), None
    if control != "automatic":
        return held(
            "no_control_stated", f"No automatic control is stated for “{name}”."
        ), None
    protects = protected_names(_text(frame, name, "relief_protects"))
    response = _number(frame, name, "relief_response_s")
    fails = _number(frame, name, "relief_failure_on_demand")
    ok = {
        "relief_failure_on_demand": fails is not None and 0.0 <= fails <= 1.0,
        "relief_protects": bool(protects),
        "relief_response_s": response is not None
        and 0.0 < response <= RELIEF_RESPONSE_MAX_S,
    }
    missing = [field for field, good in ok.items() if not good]
    start = f"“{name}” is not counted at the grid connection: "
    if missing:
        return held(
            "control_incomplete",
            start + "; ".join(_MISSING[f] for f in missing) + ".",
            missing,
        ), None
    strange = [x for x in protects if x not in known]
    if strange:
        what = (
            "are no grid connections" if len(strange) > 1 else "is no grid connection"
        )
        words = f"its control watches {_quoted(strange)}, which {what} of this site."
        return held("control_incomplete", start + words, ["relief_protects"]), None
    # A name of one cable or transformer covers all of its Links (B7).
    covered = {groups[x] for x in protects if x in groups}
    watched = tuple(c for c in connections if c in protects or groups.get(c) in covered)
    made = ReliefControl(watched, response, fails) if watched else None
    if open_ := [c for c in connections if c not in watched]:
        return held(
            "connection_not_watched",
            start + f"its control does not watch {_quoted(open_)}.",
        ), made
    source = _text(frame, name, "relief_source") or None
    return BatteryUse(name, CONTROLLED, failure_on_demand=fails, source=source), made


def not_fed(scope) -> dict[str, str]:
    """``{import Link: why}`` for those with a capacity that brings the site nothing."""
    from services.adequacy.eh_stages import SENDS_AWAY

    return {
        m.name: m.reason
        for m in scope.link_models or ()
        if m.model == "islanded" and m.reason and m.reason != SENDS_AWAY
    }


def battery_uses(
    n, side, storage, connections, known, unknown, idle=None
) -> tuple[tuple, tuple]:
    """``(storage, uses)``: the fleet's ``StorageSpec``s with their stated controls, and every battery's
    ``BatteryUse``. ``side`` is the network they were read from, ``connections`` the grid Links in use by name,
    ``known`` all of them, ``unknown`` ``unknown_causes``' answer and ``idle`` ``not_fed``'s."""
    import dataclasses

    from services.adequacy.slack import is_slack_carrier, is_slack_name
    from services.solver import bess_roles
    from services.solver.storage_inventory import SPLIT, list_storages

    counted = {s.name: s for s in storage}
    groups = connection_groups(n, known) if len(known) else {}
    uses, controls = [], {}
    for e in list_storages(side):
        frame = side.stores if e.layout == SPLIT else side.storage_units
        spec = counted.get(e.name)
        if spec is None:
            role = (
                bess_roles.store_role(frame, e.name)
                if e.layout == SPLIT
                else bess_roles.role_of(frame, e.name)
            )
            slack = is_slack_name(e.name) or is_slack_carrier(e.carrier)
            if not slack and not bess_roles.hourly_credit(role):
                uses.append(
                    BatteryUse(
                        e.name,
                        NOT_COUNTED,
                        "ups",
                        f"“{e.name}” carries the load for minutes only.",
                    )
                )
            continue
        use, controls[e.name] = _statement(frame, e.name, connections, known, groups)
        if spec.p_nom_mw <= 0.0:
            continue
        if unknown:
            words = "The app can't tell which connection limits this site."
            use = BatteryUse(e.name, UNKNOWN, "connection_unknown", words)
        elif not connections:
            unfed = [x for x in known if x in (idle or {})]
            bare = [x for x in known if x not in unfed]
            why = [f"“{x}” brings nothing: {idle[x]}." for x in unfed[:3]]
            if bare:
                verb = "have" if len(bare) > 1 else "has"
                why.append(f"{_quoted(bare)} {verb} no capacity in any hour.")
            code, tie = NOT_FED if unfed else None, " ".join(why) or None
            use = BatteryUse(e.name, OFF_GRID, code, tie)
        uses.append(
            dataclasses.replace(
                use, component="Store" if e.layout == SPLIT else "StorageUnit"
            )
        )
    specs = tuple(
        dataclasses.replace(s, control=controls[s.name]) if controls.get(s.name) else s
        for s in storage
    )
    return specs, tuple(uses)


# ── the words and the payload ──────────────────────────────────────────────


def _cause_text(cause: str, names, beside: str) -> str:
    many = len(names) > 1
    if cause == NO_OUTAGE_DATA:
        return f"Enter the outage data of {_quoted(names)}: {'they have' if many else 'it has'} none."
    if cause == LEFT_OUT:
        what = (
            "grid connections, because their"
            if many
            else "a grid connection, because its"
        )
        return f"The study can't count {_quoted(names)} as {what} yearly energy is limited."
    if cause == NOT_SEPARATING:
        ways = f"{_quoted(names)} {'are not the only ways' if many else 'is not the only way'} from the grid to the site: "
        if beside:
            return f"{ways}“{beside}” also joins the two sides. Check whether “{beside}” belongs there."
        return f"{ways}another line, transformer or link also joins the two sides. Check whether it belongs there."
    if cause == CARRIER_ONLY:
        if many:
            return (
                f"{_quoted(names)} may be grid connections: only their carriers say so. Set the role of each one that is "
                "to “Grid import”."
            )
        return (
            f"{_quoted(names)} may be the grid connection: only its carrier says so. If it is, set its role to "
            "“Grid import”."
        )
    return "Draw the grid connection as a link from the grid to the site."


#: How many batteries get a sentence of their own, and how many the assistant's list holds; the rest are counted.
NOTES_MAX, USES_MAX = 10, 25
#: The first sentences of ``_notes`` that explain the rule itself; the page folds them.
RULE_NOTES = 2


#: What to do about a connection that brings nothing.
CHECK_FEED = "If the grid does supply this site, add its supply or open the connection on its way."


def _notes(uses, causes) -> list[str]:
    """What a reader without the page's own layout says about the batteries."""
    counted = [u for u in uses if u.use != NOT_COUNTED]
    names = [u.battery for u in counted]
    if not counted:
        return []
    if causes:
        what = _quoted(names) if len(names) == 1 else "the batteries"
        return [
            f"The app can't tell which connection limits this site, so it does not count {what} after a failure.",
            *(_cause_text(*cause) for cause in causes),
        ]
    if counted[0].use == OFF_GRID:
        what = f"{_quoted(names)} counts" if len(names) == 1 else "the batteries count"
        if counted[0].code == NOT_FED:
            return [
                f"{counted[0].reason} The site is treated as off the grid, so {what} in full. {CHECK_FEED}"
            ]
        if counted[0].reason:
            return [
                f"{counted[0].reason} The site is treated as off the grid, so {what} in full. "
                "If the site has a grid connection, enter its capacity."
            ]
        return [
            f"No grid connection found: treated as off the grid, so {what} in full. "
            "If the site has a grid connection, add it."
        ]
    controlled = [u for u in counted if u.use == CONTROLLED]
    notes = [  # RULE_NOTES of them
        "When a unit or a connection has failed and a grid connection is still in use, a battery counts only if an "
        "automatic control starts it within seconds. It always counts for planned use, such as peak shaving or "
        "planned maintenance, and when no grid connection is left.",
        "The study assumes that the site can then run on its own; it does not check whether the battery or a generator "
        "can hold the voltage and frequency.",
    ]
    held = [u.reason for u in counted if u.use == HELD]
    if controlled and held:  # the result rests on it, so it goes before the rest
        notes.append(
            "Batteries without an automatic control are taken to cover the planned use first, so that the others stay "
            "free for a failure."
        )
    elif len({u.failure_on_demand for u in controlled}) > 1:
        notes.append(
            "The fullest battery is taken to cover the planned use first. While the automatic control of a battery has "
            "failed to start, the batteries whose control fails more often come first, so that the others stay free "
            "for a failure."
        )
    notes += held[:NOTES_MAX]
    if (more := len(held) - NOTES_MAX) > 0:
        what = "1 more battery is" if more == 1 else f"{more} more batteries are"
        notes.append(f"{what} not counted at the grid connection either.")
    for u in controlled[:NOTES_MAX]:
        notes.append(
            f"“{u.battery}” counts at the grid connection through its automatic control, which fails in "
            f"{100 * u.failure_on_demand:g} % of its starts."
        )
        if not u.source:
            notes.append(f"No source is given for the control of “{u.battery}”.")
    if (more := len(controlled) - NOTES_MAX) > 0:
        notes.append(
            "1 more battery counts through its own automatic control."
            if more == 1
            else f"{more} more batteries count, each through its own automatic control."
        )
    if controlled:
        notes.append(
            "The start time is not compared with how long the connection can carry an overload."
        )
    if len(controlled) > 1:
        names = _quoted(u.battery for u in controlled)
        notes.append(
            f"The app assumes that the controls of {names} fail independently of each other."
        )
    return notes


#: B4: said where the grid behind the connection is sampled as well.
GRID_AREA_NOTE = (
    "When the grid area is short of power but still delivers some, the grid connection counts as in use: a battery "
    "then counts only for planned use or through its automatic control."
)


def _separate_note(inputs, uses) -> list[str]:
    """Said where several known connections count one by one and one of them can fail: the user may have drawn one
    cable or transformer as two links."""
    from services.adequacy.mc import connection_names

    names = connection_names(inputs)
    if (
        len(names) < 2
        or not inputs.import_idx
        or inputs.connection_unknown
        or all(u.use == NOT_COUNTED for u in uses)
    ):
        return []
    first = "one can fail while the other still works. If they are"
    if len(names) > 2:
        first = "one can fail while the others still work. If some of them are"
    return [
        f"The study counts {_quoted(names)} as separate connections, so {first} one cable or transformer, the supply "
        "is less reliable than this result says. If so, enter the same text as “Physical connection” on each of them "
        "and run the study again."
    ]


def battery_field(inputs) -> dict:
    """``{"batteries": ...}``, how a run on ``inputs`` treats the batteries, or ``{}`` without one."""
    uses = tuple(getattr(inputs, "battery_uses", ()) or ())
    if not uses:
        return {}
    causes = inputs.connection_unknown
    return {
        "batteries": {
            "uses": [u.as_payload() for u in uses],
            "connection_unknown": [
                {"cause": c, "names": list(names), "beside": b or None}
                for c, names, b in causes
            ],
            "notes": _notes(uses, causes) + _separate_note(inputs, uses),
            "rule_notes": RULE_NOTES
            if not causes and any(u.use in (HELD, CONTROLLED) for u in uses)
            else 0,
        }
    }


def stored_notes(batteries) -> list[str]:
    """The sentences of a stored study's ``batteries``; none where the record is damaged. Every reader of a stored
    study takes them from here."""
    notes = batteries.get("notes") if isinstance(batteries, dict) else None
    texts = isinstance(notes, list) and all(isinstance(x, str) for x in notes)
    return notes if texts else []


def shortened(payload):
    """``payload`` for the assistant: a copy whose lists of batteries stop at ``USES_MAX``, each with its true
    ``uses_total``. The same object where no list is that long."""
    if isinstance(payload, list):
        new = [shortened(x) for x in payload]
        return new if any(a is not b for a, b in zip(new, payload)) else payload
    if not isinstance(payload, dict):
        return payload
    new = {k: shortened(v) for k, v in payload.items()}
    uses = (
        (payload.get("batteries") or {}).get("uses")
        if isinstance(payload.get("batteries"), dict)
        else None
    )
    if isinstance(uses, list) and len(uses) > USES_MAX:
        new["batteries"] = {
            **new["batteries"],
            "uses": uses[:USES_MAX],
            "uses_total": len(uses),
        }
    return new if any(new[k] is not v for k, v in payload.items()) else payload


def helped_everywhere_field(batteries) -> dict:
    """``{"battery_note": SWEEP_NOTE}`` for rows of a study whose simulation (its ``batteries``) does not count one of
    them after a failure, while the rows do; ``{}`` otherwise."""
    uses = batteries.get("uses") if isinstance(batteries, dict) else None
    held = isinstance(uses, list) and any(
        isinstance(u, dict) and u.get("use") in (HELD, UNKNOWN) for u in uses
    )
    return {"battery_note": SWEEP_NOTE} if held else {}


def plan_batteries_field(record: dict, nearest, final) -> dict:
    """``batteries`` of a finished loop: those of the plan it shows, which can hold others than the plan it started
    from; ``{}`` where neither has one."""
    row = nearest if nearest is not None else final
    if row is None:
        return {}
    shown = (row.get("mc") or {}).get("batteries")
    return {"batteries": shown} if shown or "batteries" in record else {}


def beside_helps(batteries: dict) -> bool:
    """Whether the figure beside counts every battery (one is not counted for sure) or none after a failure."""
    return any(u["use"] in (HELD, UNKNOWN) for u in batteries["uses"])


def _either(a, b):
    return [min(a[0], b[0]), max(a[1], b[1])]


def span_both(metrics: dict) -> dict:
    """``metrics`` with ranges over both figures where the app cannot tell which connection limits the site, so a goal
    reads reached or missed only when both agree (B5); a new dict. Unchanged otherwise."""
    batteries = metrics.get("batteries") or {}
    other = batteries.get("beside")
    if not other or not batteries.get("connection_unknown"):
        return metrics
    out = {
        **metrics,
        **{k: _either(metrics[k], other[k]) for k in ("lole_ci", "eue_ci")},
    }
    out["by_period"] = {
        label: {
            **row,
            **{
                k: _either(row[k], other["by_period"][label][k])
                for k in ("lole_ci", "eue_ci")
            },
        }
        for label, row in metrics["by_period"].items()
    }
    return out


def with_range_note(batteries: dict) -> dict:
    """``batteries`` with the sentence on what the range covers, where it spans both figures (``span_both``)."""
    if not batteries.get("beside") or not batteries.get("connection_unknown"):
        return batteries
    counted = [u for u in batteries["uses"] if u["use"] != NOT_COUNTED]
    whose = "battery's" if len(counted) == 1 else "batteries'"
    note = f"The range goes from the result with the {whose} help to the result without it."
    first, *rest = batteries["notes"]
    return {**batteries, "notes": [first, note, *rest]}


def undecided(metrics: dict) -> bool:
    """Whether the figure beside may decide a goal too (B5) and is missing, because the run was stopped."""
    batteries = metrics.get("batteries") or {}
    return bool(
        batteries.get("connection_unknown")
        and batteries.get("matters")
        and not batteries.get("beside")
    )


def either_h(metrics: dict) -> float | None:
    """The LOLE beside where it may be the right one as well (B5)."""
    batteries = metrics.get("batteries") or {}
    other = batteries.get("beside")
    if not other or not batteries.get("connection_unknown"):
        return None
    return float(other["lole_hours"])
