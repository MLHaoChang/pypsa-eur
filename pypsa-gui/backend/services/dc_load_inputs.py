"""The data-centre load inputs with their source and unit (DC COH 05a).

The read side of ``dc_load_update``: what the Data centre card shows and tags
"Assumed". Each input is ``{key, label, value, unit, source}``; ``source`` is
``template default`` (the project still carries the template's value) or
``user`` (stated at create, or named by a later patch). With the cooling plant
on, PUE is derived from the plant: its ``source`` says so and the stated
``pue_at_design`` is not read.
"""

from __future__ import annotations

import math

from services.dc_load_update import AMBIENT_KEYS, LABELS

TEMPLATE = "template default"
USER = "user"
PLANT = "cooling plant (derived)"


def read_inputs(project_dir, tpl, network=None, *, studied: bool = False) -> dict:
    """``{"template", "inputs": [...], "candidates", "candidate_pack"}`` for a data-centre project. ``network``
    (the open project's) supplies the plant's derived PUE; without it that
    value is None. ``studied``: the project holds an Energy Hub study. Raises ``DcBackupError`` for a project with no dc_load."""
    from services import dc_cooling_plant
    from services.adequacy.dc_backup import _meta, project_spec
    from services.dc_assumed import with_assumed

    tid, spec, planning = project_spec(project_dir, tpl)
    marker = with_assumed(_meta(project_dir), tpl)
    block = marker["dc_load"]
    assumed = set(block.get("assumed") or [])
    user_set = set(block.get("user_set") or [])
    preset = tpl.dc_load_preset(tid, planning)

    def src(field: str) -> str:
        return TEMPLATE if field in assumed else USER

    recorded = "user_set" in block  # stated at create or named by a patch

    def workload_src(key: str, value) -> str:
        if key in user_set:
            return USER
        if recorded:
            return TEMPLATE
        # A project made before the record: a value off the preset was
        # entered; one on it is read as the template's (inferred).
        return TEMPLATE if value == preset.get(key) else USER

    entered = set(spec.ambient_entered)
    inputs = [
        {
            "key": "phases",
            "label": "IT load per phase",
            "value": [
                {"cod": p.cod.isoformat(), "it_mw": p.it_mw} for p in spec.phases
            ],
            "unit": "MW",
            "source": src("phases"),
        },
        {
            "key": "utilisation",
            "label": LABELS["utilisation"],
            "value": spec.utilisation,
            "unit": None,
            "source": workload_src("utilisation", spec.utilisation),
        },
        {
            "key": "workload_mix",
            "label": LABELS["workload_mix"],
            "value": (
                spec.workload_mix.model_dump(mode="json")
                if spec.workload_mix is not None
                else None
            ),
            "unit": None,
            "source": workload_src(
                "workload_mix",
                spec.workload_mix.model_dump(mode="json")
                if spec.workload_mix is not None
                else None,
            ),
        },
        _critical(spec, src("critical_share"), studied),
        _pue(spec, network, src("pue_at_design"), dc_cooling_plant),
    ]
    units = {
        "ambient_annual_mean_c": "°C",
        "ambient_seasonal_amplitude_k": "K",
        "ambient_diurnal_amplitude_k": "K",
    }
    for key in AMBIENT_KEYS:
        row = {
            "key": key,
            "label": LABELS[key],
            "value": getattr(spec, key),
            "unit": units[key],
            "source": USER if key in entered else TEMPLATE,
        }
        if key not in entered and spec.ambient_source == "site_location":
            row["derived_from"] = "site location"
        inputs.append(row)
    from services.dc_candidates import pack_view, view

    # DC COH 12b: each gas and fuel-cell candidate with its cost source in
    # words, and whether one can be added under the project's defaults pack.
    return {
        "template": tid,
        "inputs": inputs,
        "candidates": view(tpl, spec, user_set),
        "candidate_pack": pack_view(network, tpl),
    }


def critical_shortfall(spec) -> str | None:
    """How far a stored critical share is below the IT load with its losses, in
    words; None when the critical bus carries it."""
    share, least = spec.critical_share, spec.it_share_at_design()
    if share is None or spec.cooling is not None or share >= least - 1e-9:
        return None
    it_mw = max(p.it_mw for p in spec.phases)
    facility = spec.pue_at_design * it_mw
    return (
        f"The critical bus carries less than the IT load: {share * facility:.1f} MW "
        f"against {least * facility:.1f} MW of IT load with its losses, at the design PUE "
        f"and {it_mw:g} MW of IT. The difference has no backup."
    )


def _critical(spec, source: str, studied: bool) -> dict:
    """The critical share; None follows the IT load, and the % shown is then its
    share at the design PUE. A stored share below the IT load (a project made
    before E6-04) carries a ``notice``; nothing is changed by reading it."""
    share, least = spec.critical_share, spec.it_share_at_design()
    row = {
        "key": "critical_share",
        "label": "Critical share",
        "value": share,
        "unit": "fraction",
        "display_unit": "%",
        "display_value": round((least if share is None else share) * 100, 6),
        "source": TEMPLATE if share is None else source,
    }
    short = critical_shortfall(spec)
    if short is not None:
        row["notice"] = short + (
            " The Energy Hub study was worked out with this shortfall."
            if studied
            else ""
        )
        room = 1.0 - spec.curtailable_share
        row["notice_fix"] = least <= room + 1e-9
        if not row["notice_fix"]:
            pue = math.ceil(least * spec.pue_at_design / room * 100 - 1e-9) / 100
            row["notice"] += (
                f" The app cannot correct this here, because the curtailable share of "
                f"{spec.curtailable_share * 100:g} % leaves at most {room * 100:g} % for the "
                f"critical bus. With its losses the IT load needs "
                f"{math.ceil(least * 1000 - 1e-9) / 10:g} %. Only if the real PUE at design is "
                f"{pue:g} or more, enter it: then both fit."
            )
    return row


def _pue(spec, network, source: str, plant_mod) -> dict:
    row = {
        "key": "pue_at_design",
        "label": "PUE at design",
        "value": spec.pue_at_design,
        "unit": "ratio",
        "source": source,
    }
    if spec.cooling is None:
        return row
    # The plant's PUE replaces the stated one (DC 13): say so, with its source.
    row["source"] = PLANT
    row["value"] = None
    row["stated_value_unused"] = spec.pue_at_design
    if network is None:
        row["value_note"] = "open the project to read the plant's PUE"
    else:
        out = plant_mod.outputs(network)
        periods = (out or {}).get("periods") or {}
        row["value"] = {label: p.get("pue") for label, p in periods.items()} or None
    return row
