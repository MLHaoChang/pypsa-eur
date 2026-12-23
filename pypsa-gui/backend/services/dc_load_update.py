"""Change a data-centre project's load inputs after creation (te 04, TEMPLATE-GAPS-1 Q3 (a)).

IT load (each phase's ``it_mw``), PUE at design, critical share, backup
mode and power architecture are creation-body fields (``dc_load``). This is the one writer that changes them
later: the merged spec goes through the create body's own checks
(``tpl.dc_load_spec``), the facility profile is rewritten on the network by
the same function creation uses (``apply_dc_profile_to_network``), and the
project's marker (spec, envelope, ledger) follows. Either both change or
neither does.

Backup mode and architecture move nothing in the network (the saved network
keeps the backup strings it was built with; ``dc_backup.assess`` reads the
stored mode), so they change the marker only.

The cooling plant (DC 13, GK A S2-1): ``cooling`` null turns the plant off
(each phase's override goes with it); an object replaces the spec-level block
whole, so a field it leaves out takes its default and reads as assumed in the
ledger. ``phases[i].cooling`` follows the same rule for that phase. A plant
change rewrites the plant on the network even when the two series stay the
same, and a failed update puts the plant back as it was.

The deployment-unit layout (DC 14 S3): ``layout`` null removes it, an object
replaces it whole (the ``cooling`` rule), checked and resolved by the create
body's own path. It lives in the campus electrical net only (owner C1), so it
moves the marker and never the network: no undo step, no revision bump.

The gas and fuel-cell candidates (DC COH 12b): ``ccgt_candidate``,
``scgt_candidate`` and ``fuel_cell_candidate`` move each changed unit's
generators, assumed ledger rows and finance settings together
(``services.dc_candidates``). They need the project open, since the finance
settings are the live session's solver config; a failed update puts all
three back.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

import numpy as np

from services import dc_candidates, dc_cooling_plant
from services.dc_assumed import CORRECTED_KEY

_log = logging.getLogger(__name__)

#: The ambient fields a patch may state (DC COH 05a); a stated one is "entered".
AMBIENT_KEYS = (
    "ambient_annual_mean_c",
    "ambient_seasonal_amplitude_k",
    "ambient_diurnal_amplitude_k",
)
#: The plausible range of each ambient field and its unit (a value outside it
#: is refused by its label, not by the peak check it would later trip).
AMBIENT_RANGE = {
    "ambient_annual_mean_c": (-60.0, 60.0),
    "ambient_seasonal_amplitude_k": (0.0, 60.0),
    "ambient_diurnal_amplitude_k": (0.0, 60.0),
}
AMBIENT_UNITS = {
    "ambient_annual_mean_c": "°C",
    "ambient_seasonal_amplitude_k": "K",
    "ambient_diurnal_amplitude_k": "K",
}
#: What the workload and ambient keys are called in a refusal (never the key).
LABELS = {
    "utilisation": "Workload",
    "workload_mix": "Workload mix",
    "ambient_annual_mean_c": "Ambient mean",
    "ambient_seasonal_amplitude_k": "Ambient seasonal swing",
    "ambient_diurnal_amplitude_k": "Ambient daily swing",
    **dc_candidates.LABELS,
}
#: The keys whose patch is recorded in the marker's ``user_set`` list (read route: "user").
WORKLOAD_KEYS = ("utilisation", "workload_mix", *AMBIENT_KEYS)
#: The patch keys; anything else stays a creation input. ``phases`` changes
#: only each phase's ``it_mw`` and ``cooling`` (te 20, DC 13): the COD dates
#: and the count stay.
PATCH_KEYS = (
    "phases",
    "pue_at_design",
    "critical_share",
    "backup",
    "architecture",
    "site_latitude",
    "cooling",
    "layout",
    "utilisation",
    "workload_mix",
    *AMBIENT_KEYS,
    *dc_candidates.KEYS,
)
#: The keys whose change rewrites the IT and cooling series or the cooling
#: plant (one undo step).
SERIES_KEYS = (
    "phases",
    "pue_at_design",
    "critical_share",
    "site_latitude",
    "cooling",
    *WORKLOAD_KEYS,
)
_LOADS = ["it_load", "cooling"]


class DcLoadUpdateError(ValueError):
    """A refused update: ``kind`` is the error kind, ``field`` the input at fault."""

    def __init__(
        self, message: str, field: str | None = None, kind: str = "dc_load_invalid"
    ):
        super().__init__(message)
        self.field = field
        self.kind = kind


def update_dc_load(
    project_dir,
    tpl,
    patch: dict,
    network=None,
    *,
    overwrite_series: bool = False,
    solver_state: dict | None = None,
    on_opening: Callable[[], None] | None = None,
) -> dict:
    """Apply ``patch`` to the stored spec and, when PUE or critical share
    moved, to ``network``'s it_load and cooling series. Returns
    ``{"spec": <stored spec>, "series_changed": bool}``, and ``critical_bus``
    when the edit moved the template's former fixed critical share to the IT
    load (E6-04): its peak in MW (``before_mw``, ``after_mw``) and the most the
    old bus was below the old IT load in one hour (``short_mw``).

    ``network`` is the live network to edit (None: the project is not open,
    which refuses a PUE or critical-share change). A series that no longer
    matches what the stored spec produces was edited by the user: it is
    refused (``dc_series_edited``) unless ``overwrite_series``. While the
    network's snapshots leave out steps of the stored series (a shorter range,
    a coarser step, sampled weeks), the change is refused
    (``dc_range_shortened``): the steps left out would have no load.

    ``solver_state`` is the live session's solver state (``solver_config``
    in it), which a candidate change edits under the solver-state lock.

    ``on_opening`` is set for the app's own correction (``due_on_opening``): it
    saves the corrected network, and only then are the stored spec and the mark
    written, so the two never say "corrected" over the old load. The share stays
    an assumed value, and the mark makes the correction happen once."""
    from services.adequacy.dc_backup import (
        DcBackupError,
        _meta,
        _write_meta,
        project_spec,
    )
    from services.dc_assumed import (
        drop_changed,
        share_kept_by_a_person,
        stored_list,
    )
    from services.dc_load_profile import DcLoadError, check_critical_load
    from services.template_marker import write_lock

    unknown = sorted(set(patch) - set(PATCH_KEYS))
    if unknown or not patch:
        raise DcLoadUpdateError(
            f"dc_load: only {', '.join(PATCH_KEYS)} can change after creation"
            + (f" (not {', '.join(unknown)})" if unknown else ""),
            unknown[0] if unknown else None,
        )
    try:
        tid, spec, planning = project_spec(project_dir, tpl)
    except DcBackupError as exc:
        raise DcLoadUpdateError(str(exc), exc.field) from None
    raw = spec.model_dump(mode="json")
    # Re-checking the full stored spec must not read the defaults it holds as
    # entered: an unset architecture stays unset (assumed "ac"), and the
    # ambient provenance stays as created (te 20).
    if "architecture" not in spec.model_fields_set:
        raw.pop("architecture", None)
    provenance = {
        "ambient_source": spec.ambient_source,
        "ambient_entered": list(spec.ambient_entered),
    }
    for key in AMBIENT_KEYS:
        if key in patch:
            raw[key] = _ambient_value(patch[key], key)
    if any(k in patch for k in AMBIENT_KEYS):
        provenance = _stated_ambient(raw, patch)
    for key, value in patch.items():
        if key in AMBIENT_KEYS:
            continue
        if key == "backup":
            if not isinstance(value, dict):
                raise DcLoadUpdateError(
                    "dc_load.backup: must be an object", "dc_load.backup"
                )
            raw["backup"] = {**raw.get("backup", {}), **value}
        elif key == "phases":
            raw["phases"] = _phases(raw["phases"], value)
        elif key == "site_latitude":
            provenance = _rederive_ambient(tpl, raw, value)
        elif key == "cooling":
            raw["cooling"] = _cooling(value, "dc_load.cooling")
        elif key in dc_candidates.KEYS:
            try:
                raw[key] = dc_candidates.normalised(key, value)
            except dc_candidates.CandidateError as exc:
                raise DcLoadUpdateError(str(exc), exc.field) from None
            if raw[key] is None:
                raw.pop(key, None)  # off is absent: a default create's bytes
        elif (
            key == "workload_mix" and value is not None and not isinstance(value, dict)
        ):
            raise DcLoadUpdateError(
                "Workload mix: must be an object or null (the assumed shape)",
                "dc_load.workload_mix",
            )
        else:  # ``layout`` too: replaced whole, checked by ``dc_load_spec``
            raw[key] = value
    if raw.get("cooling") is None:
        _drop_phase_cooling(raw["phases"], patch.get("phases"))
    try:
        # Every phase is checked, built or not: a spec-level plant change that
        # conflicts with a phase's override is refused by field (C13-1).
        checked = tpl.dc_load_spec(tid, raw, planning)
    except DcLoadError as exc:
        raise DcLoadUpdateError(
            _labelled(str(exc), exc.field, patch), exc.field
        ) from None
    checked = checked.model_copy(update=provenance)

    series_changed = any(
        _stated(checked, k) != _stated(spec, k) for k in SERIES_KEYS if k in patch
    )
    # Cleared by the edit, or moved below because it was the template's.
    share_now_follows_it = (
        spec.critical_share is not None
        and checked.critical_share is None
        and checked.cooling is None
    )
    kept = False
    short_mw = 0.0
    if series_changed or patch.get("critical_share") is not None:
        # A stored share below the IT load never blocks an edit that leaves the
        # load as it is, such as the backup's.
        stored_share = (
            "critical_share" not in patch
            and checked.cooling is None
            and checked.critical_share is not None
        )
        if stored_share and _series_stay(network, tpl, tid, checked, planning):
            kept = True
        elif stored_share and share_kept_by_a_person(_meta(project_dir)):
            # Undone after the correction on opening: no edit moves it, and it
            # refuses none that it was not refused for before.
            kept = checked.it_share_at_design() <= 1.0
        elif stored_share and _share_is_the_templates(project_dir, tpl):
            # With no room beside the curtailable share it stays, with its notice
            # (``dc_load_inputs``); a PUE that cannot hold the losses is refused.
            least = checked.it_share_at_design()
            share_now_follows_it = least + checked.curtailable_share <= 1.0 + 1e-9
            kept = not share_now_follows_it and least <= 1.0
        try:
            if (
                share_now_follows_it
            ):  # again, for what reads the critical load (a layout's counts)
                raw["critical_share"] = None
                checked = tpl.dc_load_spec(tid, raw, planning).model_copy(
                    update=provenance
                )
            if not kept:
                check_critical_load(checked)
        except DcLoadError as exc:
            raise DcLoadUpdateError(
                _labelled(str(exc), exc.field, patch), exc.field
            ) from None
    units = dc_candidates.changed(spec, checked)
    if units and (network is None or solver_state is None):
        raise DcLoadUpdateError(
            f"{LABELS[units[0]]}: open the project to change a candidate",
            f"dc_load.{units[0]}",
            "project_not_open",
        )
    from services.user_timeseries import (
        _refresh_rewritten,
        _stored_series_of,
        stored_beyond_the_snapshots,
    )

    stored_series = _stored_series_of(network)
    saved = None
    if series_changed:
        if (
            network is None
            or "it_load" not in network.loads_t.p_set.columns
            or "cooling" not in network.loads_t.p_set.columns
        ):
            raise DcLoadUpdateError(
                "dc_load: open the project to change the IT load, PUE, critical share, "
                "cooling plant, workload or ambient",
                None,
                "project_not_open",
            )
        beyond = stored_beyond_the_snapshots(network, dc_cooling_plant.SERIES_NAMES)
        if beyond is not None:
            steps = beyond.get_level_values(-1).unique().sort_values()
            step_h = steps.to_series().diff().min().total_seconds() / 3600
            raise DcLoadUpdateError(
                "dc_load: the project's time steps leave out part of the stored load "
                f"({steps[0]:%Y-%m-%d %H:%M} to {steps[-1]:%Y-%m-%d %H:%M}, one value "
                f"every {step_h:g} h), so this change would leave that part without a "
                "load. Set the full time range with all its periods, that time step and "
                "no sampled weeks, make the change, then set the time steps back",
                None,
                "dc_range_shortened",
            )
        saved = network.loads_t.p_set[_LOADS].copy()
        if not overwrite_series and not _matches_spec(
            network, tpl, tid, spec, planning, saved
        ):
            raise DcLoadUpdateError(
                "dc_load: the IT load or cooling series was edited since creation; "
                "changing the IT load, PUE or critical share would replace it",
                None,
                "dc_series_edited",
            )
        if share_now_follows_it and spec.cooling is None:
            needed = _series_of(
                network,
                tpl,
                tid,
                spec.model_copy(update={"critical_share": None}),
                planning,
            )["it_load"]
            short_mw = max(0.0, float((needed - saved["it_load"]).max()))
        plant = dc_cooling_plant.capture(network)
        try:
            tpl.apply_dc_profile_to_network(network, tid, checked, planning)
        except Exception:
            network.loads_t.p_set[_LOADS] = saved
            dc_cooling_plant.restore(network, plant)
            raise
        # A phase that is not in service in any modelled hour (a single-year
        # phase from a later year) moves the spec, not the series (GK A F2).
        # A plant change can leave both series as they were and still move
        # the plant (its storage, water, chiller size or assumed fields).
        series_changed = not network.loads_t.p_set[_LOADS].equals(
            saved
        ) or not _same_plant(plant, dc_cooling_plant.capture(network))
        if not series_changed:
            saved = None
    picked = None  # the candidates' network side and solver config, to put back
    if units:
        try:
            picked = _apply_candidates(
                tpl, tid, planning, checked, units, network, solver_state
            )
        except Exception as exc:
            if saved is not None:
                network.loads_t.p_set[_LOADS] = saved
                dc_cooling_plant.restore(network, plant)
            if isinstance(exc, dc_candidates.CandidateError):
                raise DcLoadUpdateError(str(exc), exc.field, exc.kind) from None
            raise
    try:
        if on_opening is not None:
            on_opening()
        with write_lock(project_dir):
            meta = _meta(project_dir)
            old = meta["dc_load"]
            block = tpl.dc_load_meta(tid, checked)
            # The saved network keeps the backup strings it was created with.
            if "network_backup_mode" in old:
                block["network_backup_mode"] = old["network_backup_mode"]
            else:
                block.pop("network_backup_mode", None)
            meta["dc_load"] = {**old, **block}
            named = [k for k in (*WORKLOAD_KEYS, *dc_candidates.KEYS) if k in patch]
            if named:  # DC COH 05a, 12b: the read route's "user" source
                meta["dc_load"]["user_set"] = sorted(
                    {*(old.get("user_set") or []), *named}
                )
            # A removed layout takes its resolved counts with it (GK A (54) 8).
            if "layout" not in block:
                meta["dc_load"].pop("layout", None)
            if units:
                meta["ledger"] = dc_candidates.ledger(
                    meta.get("ledger", []), tpl, tid, planning, checked, units
                )
            stored = stored_list(old)
            # te 20 S2: a field the patch names is no longer the template's,
            # even at the same value. A project without a readable list (made
            # before it) keeps none: its marks are worked out at read time.
            if stored is not None:
                meta["dc_load"]["assumed"] = (
                    stored if on_opening is not None else drop_changed(stored, patch)
                )
            if on_opening is not None:
                meta[CORRECTED_KEY] = True
            _write_meta(project_dir, meta)
    except Exception:
        if saved is not None:
            network.loads_t.p_set[_LOADS] = saved
            dc_cooling_plant.restore(network, plant)
        if picked is not None:
            _restore_candidates(network, solver_state, picked)
        raise
    _refresh_rewritten(network, stored_series)
    return {
        "spec": meta["dc_load"]["spec"],
        "series_changed": series_changed or bool(units),
        "spec_changed": _values(meta["dc_load"]["spec"]) != _values(old.get("spec")),
        **(
            {
                "critical_bus": {
                    "before_mw": float(saved["it_load"].max()),
                    "after_mw": float(network.loads_t.p_set["it_load"].max()),
                    "short_mw": short_mw,
                }
            }
            if share_now_follows_it
            and saved is not None
            and not np.allclose(network.loads_t.p_set["it_load"], saved["it_load"])
            else {}
        ),
    }


def due_on_opening(project_dir, tpl) -> bool:
    """Whether the app may correct this project's critical share when it is
    opened (E6-04): too small, never typed, with room for the IT load, and not
    corrected before. An undo leaves the mark, so it holds for everyone. The
    marker may come from an imported file: whatever cannot be read is not due."""
    from services.adequacy.dc_backup import _meta, project_spec
    from services.dc_load_inputs import critical_shortfall

    try:
        if _meta(project_dir).get(CORRECTED_KEY, False) is not False:
            return False
        _tid, spec, _planning = project_spec(project_dir, tpl)
        return (
            critical_shortfall(spec) is not None
            and spec.it_share_at_design() + spec.curtailable_share <= 1.0 + 1e-9
            and _share_is_the_templates(project_dir, tpl)
        )
    except Exception as exc:  # noqa: BLE001 - see the docstring
        _log.info(
            "no correction on opening: unreadable set-up (%s)", type(exc).__name__
        )
        return False


def _share_is_the_templates(project_dir, tpl) -> bool:
    """The stored critical share was never typed (``services.dc_assumed``)."""
    from services.adequacy.dc_backup import _meta
    from services.dc_assumed import with_assumed

    block = with_assumed(_meta(project_dir), tpl)["dc_load"]
    return "critical_share" in (block.get("assumed") or [])


def _apply_candidates(tpl, tid, planning, checked, units, network, solver_state):
    """Move ``units``' generators to those of a build with ``checked``, then
    their finance settings in the live solver config, under its lock (read
    there, so a concurrent finance edit to another unit stays). Returns what
    ``_restore_candidates`` puts back; on a failure both are back already."""
    from services.pypsa_service import PyPSAService

    dc_candidates.check_pack(network, tpl, units, dc_candidates.stated(checked))
    ref = tpl.BUILDERS[tid](planning=planning, load_spec=checked)
    taken = dc_candidates.capture(network)
    try:
        dc_candidates.apply(network, ref, units)
        with PyPSAService.get_solver_state_lock():
            old = solver_state.get("solver_config")
            if old is not None:
                fields = dc_candidates.finance(
                    dc_candidates.config_dict(old), tpl, tid, planning, checked, units
                )
                solver_state["solver_config"] = dc_candidates.with_config(old, fields)
    except Exception:
        dc_candidates.restore(network, taken)
        raise
    return {"network": taken, "config": old, "set": solver_state.get("solver_config")}


def _restore_candidates(network, solver_state, picked: dict) -> None:
    """Put back what ``_apply_candidates`` changed. The solver config goes
    back only while it is still the one this update set: a later writer's
    config is never overwritten."""
    from services.pypsa_service import PyPSAService

    dc_candidates.restore(network, picked["network"])
    with PyPSAService.get_solver_state_lock():
        if solver_state.get("solver_config") is picked["set"]:
            solver_state["solver_config"] = picked["config"]


def _values(spec) -> dict:
    """A stored spec without its ambient provenance: re-stating a value the
    spec already holds moves the provenance only, not the inputs."""
    drop = ("ambient_source", "ambient_entered")
    return {k: v for k, v in (spec or {}).items() if k not in drop}


def _ambient_value(value, key: str) -> float:
    """A stated ambient field: a finite number (a string, a boolean or NaN is
    refused, not coerced); the sign rule for the swings is the spec's own."""
    import math

    ok = (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(value)
    )
    if not ok:
        raise DcLoadUpdateError(f"{LABELS[key]}: enter a number", f"dc_load.{key}")
    lo, hi = AMBIENT_RANGE[key]
    if not lo <= value <= hi:
        raise DcLoadUpdateError(
            f"{LABELS[key]}: enter a value from {lo:g} to {hi:g} ({AMBIENT_UNITS[key]})",
            f"dc_load.{key}",
        )
    return float(value)


def _stated_ambient(raw: dict, patch: dict) -> dict:
    """Provenance once the patch states ambient fields: each is "entered" and
    keeps its value through a later site move; the rest keep the source they
    had (site location or default); all three stated reads "entered"."""
    entered = [
        k for k in AMBIENT_KEYS if k in patch or k in raw.get("ambient_entered", [])
    ]
    raw["ambient_entered"] = entered
    if len(entered) == len(AMBIENT_KEYS):
        source = "entered"
    else:
        source = "site_location" if raw.get("site_latitude") is not None else "default"
    raw["ambient_source"] = source
    return {"ambient_source": source, "ambient_entered": entered}


def _labelled(message: str, field: str | None, patch: dict) -> str:
    """``message`` with its field key swapped for the label when the patch
    named that key (DC COH 05a); other refusals read as they always did."""
    key = (field or "").removeprefix("dc_load.").split(".")[0]
    if key in LABELS and key in patch:
        head, _, tail = message.partition(": ")
        return f"{LABELS[key]}: {tail or head}"
    return message


def _rederive_ambient(tpl, raw: dict, latitude) -> dict:
    """Set ``raw``'s site latitude and re-draw the ambient fields the user did
    not enter from that latitude's climate zone (04b): the ambient is fixed at
    create, and this is the one way it follows a moved site. The rule is
    create's own (``_apply_ambient_source``), fed the fields the user entered,
    so a re-derive gives the spec a create with the same entries would.

    ``ambient_peak_day`` is never recorded as entered, so a peak day stated in
    an API create body is re-drawn from the hemisphere. Returns the provenance
    (``ambient_source``, ``ambient_entered``) to store."""
    from services.dc_load_profile import DcLoadError

    stated = {k: raw[k] for k in raw.get("ambient_entered", []) if k in raw}
    merged: dict = {}
    try:
        tpl._apply_ambient_source(merged, {**stated, "site_latitude": latitude})
    except DcLoadError as exc:
        raise DcLoadUpdateError(
            "Site latitude: must be a number from -90 to 90", exc.field
        ) from None
    provenance = {k: merged.pop(k) for k in ("ambient_source", "ambient_entered")}
    raw.update(merged)
    return provenance


def _stated(spec, key):
    """``spec``'s ``key`` as it is stored: a cooling block (spec-level or a
    phase's) by its stated fields, so a field newly stated at its default is a
    change (its ledger source moves from assumed to entered)."""
    value = getattr(spec, key)
    if isinstance(value, list):
        return [
            v.model_dump(mode="json") if hasattr(v, "model_dump") else v for v in value
        ]
    return value.model_dump(mode="json") if hasattr(value, "model_dump") else value


def _same_plant(a: dict | None, b: dict | None) -> bool:
    """Whether two ``dc_cooling_plant.capture`` results hold the same plant."""
    if a is None or b is None:
        return a is b
    for key, x in a.items():
        y = b[key]
        if isinstance(x, dict) and key.endswith("_t"):
            if x.keys() != y.keys() or not all(x[k].equals(y[k]) for k in x):
                return False
        elif hasattr(x, "equals"):
            if not x.equals(y):
                return False
        elif x != y:
            return False
    return True


def _cooling(value, where: str):
    """A cooling block from a patch: None (no plant, or no override) or an
    object that replaces the block whole; its fields are checked with the
    rest of the spec (``tpl.dc_load_spec``), so a refusal names them."""
    if value is not None and not isinstance(value, dict):
        raise DcLoadUpdateError(
            f"{where}: must be an object (the whole cooling block) or null (off)", where
        )
    return value


def _drop_phase_cooling(phases: list, patched) -> None:
    """With the plant off, no phase keeps an override: turning the plant off
    takes each stored one with it, and a patch that sets one is refused by
    that phase's field."""
    for i, p in enumerate(phases):
        sent = patched[i] if isinstance(patched, list) and i < len(patched) else None
        if isinstance(sent, dict) and sent.get("cooling") is not None:
            where = f"dc_load.phases[{i}].cooling"
            raise DcLoadUpdateError(
                f"{where}: a phase's cooling override needs the cooling plant on "
                "(set cooling first)",
                where,
            )
        p.pop("cooling", None)


def _phases(stored: list, value) -> list:
    """The stored phases with each ``it_mw`` (and ``cooling``, DC 13) from
    ``value``: the same count, the same COD dates, and a finite IT load above
    0 (te 20, GK A E2). A phase's ``cooling`` null removes its override, an
    object replaces it whole; left out, the stored one stays."""
    import math

    if not isinstance(value, list) or len(value) != len(stored):
        raise DcLoadUpdateError(
            f"dc_load.phases: send all {len(stored)} phases; "
            "only each phase's IT load can change after creation",
            "dc_load.phases",
        )
    out = []
    for i, (old, new) in enumerate(zip(stored, value)):
        where = f"dc_load.phases[{i}]"
        if not isinstance(new, dict) or set(new) - {"cod", "it_mw", "cooling"}:
            raise DcLoadUpdateError(
                f"{where}: only it_mw and cooling can change after creation", where
            )
        if "cod" in new and str(new["cod"]) != str(old["cod"]):
            raise DcLoadUpdateError(
                f"{where}.cod: the in-service date is fixed after creation",
                f"{where}.cod",
            )
        it = new.get("it_mw", old["it_mw"])
        try:
            # An integer too large for a float raises here, not a 500 (review).
            ok = (
                not isinstance(it, bool)
                and isinstance(it, (int, float))
                and math.isfinite(float(it))
                and it > 0
            )
        except OverflowError:
            ok = False
        if not ok:
            raise DcLoadUpdateError(
                f"{where}.it_mw: enter a number above 0 (MW)", f"{where}.it_mw"
            )
        row = {**old, "it_mw": float(it)}
        if "cooling" in new:
            row["cooling"] = _cooling(new["cooling"], f"{where}.cooling")
            if row["cooling"] is None:
                row.pop("cooling")
        out.append(row)
    return out


def _matches_spec(network, tpl, tid, spec, planning, current) -> bool:
    """Whether the two series are what ``spec`` produces (nobody edited them)."""
    return bool(_series_of(network, tpl, tid, spec, planning).equals(current))


def _series_stay(network, tpl, tid, spec, planning) -> bool:
    """Whether ``spec`` leaves the open project's two series as they are."""
    if network is None or not set(_LOADS) <= set(network.loads_t.p_set.columns):
        return False
    return _matches_spec(
        network, tpl, tid, spec, planning, network.loads_t.p_set[_LOADS].copy()
    )


def _series_of(network, tpl, tid, spec, planning):
    """The two series ``spec`` produces; ``network`` is left as it was."""
    current = network.loads_t.p_set[_LOADS].copy()
    plant = dc_cooling_plant.capture(network)
    try:
        tpl.apply_dc_profile_to_network(network, tid, spec, planning)
        return network.loads_t.p_set[_LOADS].copy()
    finally:
        network.loads_t.p_set[_LOADS] = current
        dc_cooling_plant.restore(network, plant)
