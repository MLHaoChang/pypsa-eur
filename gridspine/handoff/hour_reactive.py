# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Whether a campus hour is handed over before or after its reactive correction.

The study's reactive check (``static.campus_reactive.reactive_need``) switches
the steps of the capacitor banks and shunt reactors and sets the converters'
Mvar, so that the hour is inside the Q band at the PCC. Both belong to one
load flow: a file with the steps alone would not have the study's voltages.
"""

from __future__ import annotations

import dataclasses

#: The reactive check stops within this of the band (``reactive_need``'s ``tol``); a smaller gap is none.
TOLERANCE_MVAR = 0.01


@dataclasses.dataclass(frozen=True)
class HourReactive:
    """
    One hour's dispatch as the study stored it: ``setpoints`` for
    ``static.campus_flow.apply_setpoints``, or None with ``why`` there is none.
    ``not_installed_mvar`` is what the installed equipment is short of the band
    (+ capacitive, - inductive); no file holds it. ``why`` is whole sentences:
    the page shows them beside the case.
    """

    setpoints: dict | None = None
    not_installed_mvar: float = 0.0
    why: str = "No reactive check of this hour was given."


def reactive_manifest(hour, reactive: HourReactive, filters=()) -> dict:
    """
    The manifest's ``reactive``: ``state`` (``before`` or ``after``), ``text`` for people, and the dispatch.

    ``filters`` (``harmonic_filter_export.FilterBranch``) are the harmonic filter branches in the same file. The
    study's reactive check does not count them, so the text and ``filters`` name them.
    """
    held = _hour_state(hour, reactive)
    if filters:
        named = ", ".join(f"{b.name} at {b.bus} ({b.q_mvar:.2f} Mvar)" for b in filters)
        held["text"] += (
            f" The harmonic filter comes on top of this hour: {named}, at nominal voltage. The study's reactive check "
            "does not count it, so the exchange at the connection point is not the study's."
        )
        held["filters"] = [
            {"name": b.name, "bus": b.bus, "q_mvar": b.q_mvar} for b in filters
        ]
    return {"reactive": held}


def _hour_state(hour, reactive: HourReactive) -> dict:
    if reactive.setpoints is None:
        text = (
            f"This case is hour {hour} before reactive correction: any capacitor banks and shunt reactors are switched "
            f"off, and the converters give 0 Mvar. {reactive.why}"
        )
        return {"state": "before", "text": text, "why": reactive.why}
    text = (
        f"This case is hour {hour} after reactive correction: the steps of the capacitor banks and shunt reactors and "
        "the converters' Mvar are those of the study's reactive check of this hour, and the dynamic models start there."
    )
    short = reactive.not_installed_mvar
    if abs(short) < TOLERANCE_MVAR:
        short = 0.0
    if short:
        text += (
            f" The installed equipment does not reach the band: {abs(short):.2f} Mvar "
            f"({'capacitive' if short > 0 else 'inductive'}) are missing. They are in no file."
        )
    sgen, steps, taps = (
        dict(reactive.setpoints.get(k) or {})
        for k in ("sgen_q", "shunt_step", "trafo_tap")
    )
    if taps:
        text += (
            " The tap positions that the study set for this hour are in the case too."
        )
    if not short and not any((*sgen.values(), *steps.values(), *taps)):
        text += " None was needed: the hour is inside the band without it."
    return {
        "state": "after",
        "text": text,
        "converters_mvar": sgen,
        "steps": steps,
        **({"taps": taps} if taps else {}),
        "not_installed_mvar": short,
    }


def reactive_readme(manifest) -> list[str]:
    """The README's section."""
    m = manifest["reactive"]
    rows = [
        f"- {unit}: {q:.4g} Mvar" for unit, q in m.get("converters_mvar", {}).items()
    ]
    rows += [f"- {name}: tap position {pos}" for name, pos in m.get("taps", {}).items()]
    return [
        "## Reactive power of the hour",
        "",
        m["text"],
        "",
        *([*rows, ""] if rows else []),
    ]
