"""DC chain 06b: the project's sub-second load settings, stored in its template marker.

``meta["dc_hires"]`` holds ``{"load": HiresLoadSettings, "smoothing": SmoothingSettings, "assumed": bool}``.
These are the settings a run must have been made from to read current (`load_smoothing_view.current_manifest`),
so an Expert edit marks the stored run out of date without touching it.

``revision`` is the sha256 of the stored block ("none" while unset). A save names the revision it read
(``base``); a block changed since is `SettingsChanged` (409), so two editors never overwrite each other silently.

``assumed`` is true only for the block `ensure` writes when a run is asked for with nothing stored: the
defaults with seed 1 (GK B (98) choice (a)). It clears when the settings are saved.
"""

from __future__ import annotations

import hashlib
import json

from models.dc_hires_spec import HiresLoadSettings
from models.load_smoothing import SmoothingSettings

KEY = "dc_hires"
NO_REVISION = "none"
ASSUMED_SEED = 1


class SettingsChanged(Exception):
    """The stored settings are not the revision the editor read."""


class StoredSettingsInvalid(Exception):
    """The stored block does not validate against the current models; it is kept for the user to fix."""


class SettingsUnreadable(Exception):
    """The project has no template marker to store settings in."""


def _block(meta) -> dict | None:
    block = meta.get(KEY) if isinstance(meta, dict) else None
    return block if isinstance(block, dict) else None


def revision(block: dict | None) -> str:
    if block is None:
        return NO_REVISION
    return hashlib.sha256(json.dumps(block, sort_keys=True).encode()).hexdigest()


def stored_block(project_dir) -> dict | None:
    from services.template_marker import read_marker

    return _block(read_marker(project_dir))


def parse(block: dict | None) -> tuple[HiresLoadSettings, SmoothingSettings] | None:
    """The block's settings, or None when it is missing or does not validate (a run never reads current then)."""
    if block is None:
        return None
    try:
        return (
            HiresLoadSettings.model_validate(block.get("load")),
            SmoothingSettings.model_validate(block.get("smoothing")),
        )
    except ValueError:
        return None


def project_settings(project_dir) -> tuple[HiresLoadSettings, SmoothingSettings] | None:
    return parse(stored_block(project_dir))


def _encode(
    load: HiresLoadSettings, smoothing: SmoothingSettings, assumed: bool
) -> dict:
    return {
        "load": load.model_dump(mode="json"),
        "smoothing": smoothing.model_dump(mode="json"),
        "assumed": assumed,
    }


def _write(project_dir, mutate) -> dict:
    """Read, change and write the marker under its file lock; ``mutate(old_block) -> new_block | None``."""
    from services.adequacy.dc_backup import DcBackupError, _meta, _write_meta
    from services.template_marker import write_lock

    with write_lock(project_dir):
        try:
            meta = _meta(project_dir)
        except DcBackupError as err:
            raise SettingsUnreadable(str(err)) from err
        new = mutate(_block(meta))
        if new is not None:
            meta[KEY] = new
            _write_meta(project_dir, meta)
        return _block(meta)


def save(
    project_dir, load: HiresLoadSettings, smoothing: SmoothingSettings, base: str
) -> dict:
    """Store the settings the editor saved (``assumed`` cleared); `SettingsChanged` when ``base`` is stale."""

    def mutate(old):
        if revision(old) != base:
            raise SettingsChanged(base)
        return _encode(load, smoothing, False)

    return _write(project_dir, mutate)


def ensure(project_dir) -> tuple[HiresLoadSettings, SmoothingSettings]:
    """The stored settings; with none stored, the defaults with seed 1, written with ``assumed`` true under the
    same lock (never without the flag). A stored block that no longer validates is `StoredSettingsInvalid`,
    never overwritten: the user's settings are not replaced by defaults behind their back."""
    out = {}

    def mutate(old):
        parsed = parse(old)
        if parsed is not None:
            out["settings"] = parsed
            return None
        if old is not None:
            raise StoredSettingsInvalid(KEY)
        load, smoothing = HiresLoadSettings(seed=ASSUMED_SEED), SmoothingSettings()
        out["settings"] = (load, smoothing)
        return _encode(load, smoothing, True)

    _write(project_dir, mutate)
    return out["settings"]


def _bounds(model) -> dict:
    """Per field, the bounds the model's JSON schema states (``minimum``/``exclusiveMinimum``/... and ``enum``)."""
    keys = ("minimum", "exclusiveMinimum", "maximum", "exclusiveMaximum", "enum")
    out = {}
    for name, prop in model.model_json_schema()["properties"].items():
        options = prop.get("anyOf", [prop])
        row = {k: o[k] for o in options for k in keys if k in o}
        row["nullable"] = any(o.get("type") == "null" for o in options)
        out[name] = row
    return out


def settings_view(project_dir, spec) -> dict:
    """What the Expert form reads: the stored settings, the revision to save against, the defaults, each
    field's bounds, and the spec's workload terms (read only here; the load form edits them)."""
    block = stored_block(project_dir)
    parsed = parse(block)
    return {
        "revision": revision(block),
        "load": parsed[0].model_dump(mode="json") if parsed else None,
        "smoothing": parsed[1].model_dump(mode="json") if parsed else None,
        "assumed": bool(block.get("assumed")) if parsed else False,
        "defaults": {
            "load": {
                k: f.default
                for k, f in HiresLoadSettings.model_fields.items()
                if not f.is_required()
            },
            "smoothing": SmoothingSettings().model_dump(mode="json"),
        },
        "bounds": {
            "load": _bounds(HiresLoadSettings),
            "smoothing": _bounds(SmoothingSettings),
        },
        "workload": None
        if spec is None
        else {
            "utilisation": spec.utilisation,
            "workload_mix": spec.workload_mix.model_dump(mode="json")
            if spec.workload_mix is not None
            else None,
        },
    }
