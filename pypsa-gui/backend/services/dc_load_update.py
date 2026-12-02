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
"""

from __future__ import annotations

#: The patch keys; anything else stays a creation input. ``phases`` changes
#: only each phase's ``it_mw`` (te 20): the COD dates and the count stay.
PATCH_KEYS = (
    "phases",
    "pue_at_design",
    "critical_share",
    "backup",
    "architecture",
    "site_latitude",
)
#: The keys whose change rewrites the IT and cooling series (one undo step).
SERIES_KEYS = ("phases", "pue_at_design", "critical_share", "site_latitude")
#: What a re-derive from the site latitude moves: the ambient fields it did not
#: keep (04b). Compared with the series keys to see whether the load changed.
_AMBIENT_SPEC_KEYS = (
    "ambient_annual_mean_c",
    "ambient_seasonal_amplitude_k",
    "ambient_diurnal_amplitude_k",
    "ambient_peak_day",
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
    project_dir, tpl, patch: dict, network=None, *, overwrite_series: bool = False
) -> dict:
    """Apply ``patch`` to the stored spec and, when PUE or critical share
    moved, to ``network``'s it_load and cooling series. Returns
    ``{"spec": <stored spec>, "series_changed": bool}``.

    ``network`` is the live network to edit (None: the project is not open,
    which refuses a PUE or critical-share change). A series that no longer
    matches what the stored spec produces was edited by the user: it is
    refused (``dc_series_edited``) unless ``overwrite_series``."""
    from services.adequacy.dc_backup import (
        DcBackupError,
        _meta,
        _write_meta,
        project_spec,
    )
    from services.dc_assumed import drop_changed, stored_list
    from services.dc_load_profile import DcLoadError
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
    for key, value in patch.items():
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
        else:
            raw[key] = value
    try:
        checked = tpl.dc_load_spec(tid, raw, planning)
    except DcLoadError as exc:
        raise DcLoadUpdateError(str(exc), exc.field) from None
    checked = checked.model_copy(update=provenance)

    series_changed = any(
        getattr(checked, k) != getattr(spec, k)
        for k in (*SERIES_KEYS, *_AMBIENT_SPEC_KEYS)
        if k in patch or ("site_latitude" in patch and k in _AMBIENT_SPEC_KEYS)
    )
    saved = None
    if series_changed:
        if (
            network is None
            or "it_load" not in network.loads_t.p_set.columns
            or "cooling" not in network.loads_t.p_set.columns
        ):
            raise DcLoadUpdateError(
                "dc_load: open the project to change the IT load, PUE or critical share",
                None,
                "project_not_open",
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
        try:
            tpl.apply_dc_profile_to_network(network, tid, checked, planning)
        except Exception:
            network.loads_t.p_set[_LOADS] = saved
            raise
        # A phase that is not in service in any modelled hour (a single-year
        # phase from a later year) moves the spec, not the series (GK A F2).
        series_changed = not network.loads_t.p_set[_LOADS].equals(saved)
        if not series_changed:
            saved = None
    try:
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
            stored = stored_list(old)
            # te 20 S2: a field the patch names is no longer the template's,
            # even at the same value. A project without a readable list (made
            # before it) keeps none: its marks are worked out at read time.
            if stored is not None:
                meta["dc_load"]["assumed"] = drop_changed(stored, patch)
            _write_meta(project_dir, meta)
    except Exception:
        if saved is not None:
            network.loads_t.p_set[_LOADS] = saved
        raise
    return {"spec": meta["dc_load"]["spec"], "series_changed": series_changed}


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


def _phases(stored: list, value) -> list:
    """The stored phases with each ``it_mw`` from ``value``: the same count,
    the same COD dates, and a finite IT load above 0 (te 20, GK A E2)."""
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
        if not isinstance(new, dict) or set(new) - {"cod", "it_mw"}:
            raise DcLoadUpdateError(
                f"{where}: only it_mw can change after creation", where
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
        out.append({**old, "it_mw": float(it)})
    return out


def _matches_spec(network, tpl, tid, spec, planning, current) -> bool:
    """Whether the two series are what ``spec`` produces (nobody edited them)."""
    try:
        tpl.apply_dc_profile_to_network(network, tid, spec, planning)
        return bool(network.loads_t.p_set[_LOADS].equals(current))
    finally:
        network.loads_t.p_set[_LOADS] = current
