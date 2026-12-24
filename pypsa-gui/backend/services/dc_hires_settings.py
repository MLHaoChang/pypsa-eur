"""DC chain 06b: the project's sub-second load settings, stored in its template marker.

``meta["dc_hires"]`` holds ``{"load": HiresLoadSettings, "smoothing": SmoothingSettings, "assumed": false}``,
written only by an Expert save. The *effective* settings (`effective`) are what a run is made from and what it
must have been made from to read current (`load_smoothing_view.current_manifest`): the stored block, or, while
none is stored, the defaults with seed 1, assumed (GK B (98) choice (a), amended). Nothing is written for the
defaults: a Generate never detaches a sensitivity case from its base's marker by an implicit write. An Expert
edit marks the stored run out of date without touching it; so does a change to the defaults while unset.

``revision`` is the sha256 of the stored block ("none" while unset). A save names the revision it read
(``base``); a block changed since is `SettingsChanged` (409), so two editors never overwrite each other silently.

``assumed`` is true while nothing is stored (the effective settings are the seed-1 defaults).
"""

from __future__ import annotations

import hashlib
import json

from pydantic import ValidationError

from models.dc_hires_spec import HiresLoadSettings
from models.load_smoothing import SmoothingSettings

KEY = "dc_hires"
NO_REVISION = "none"
ASSUMED_SEED = 1


class SettingsChanged(Exception):
    """The stored settings are not the revision the editor read."""


class StoredSettingsInvalid(Exception):
    """The stored block does not validate against the current models; it is kept for the user to fix. ``field``
    names the first setting refused (``smoothing.torsional_shaping``); the text says it with its stored value."""

    def __init__(self, field: str, why: str):
        super().__init__(f"{field} {why}")
        self.field = field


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


def parse(block: dict) -> tuple[HiresLoadSettings, SmoothingSettings] | None:
    """A stored block's settings, or None when it does not validate (a run never reads current then)."""
    try:
        return (
            HiresLoadSettings.model_validate(block.get("load")),
            SmoothingSettings.model_validate(block.get("smoothing")),
        )
    except ValueError:
        return None


def _refusal(block: dict) -> StoredSettingsInvalid:
    """What `parse` refused in ``block``: the first setting that does not validate, with its stored value."""
    for group, model in (("load", HiresLoadSettings), ("smoothing", SmoothingSettings)):
        try:
            model.model_validate(block.get(group))
        except ValidationError as err:
            first = err.errors()[0]
            loc = ".".join((group, *map(str, first["loc"])))
            stored = (
                "" if first["type"] == "missing" else f"is {first['input']!r:.80}: "
            )
            return StoredSettingsInvalid(loc, stored + first["msg"])
    raise AssertionError("the block validates")  # `parse` runs the same two models


def defaults() -> tuple[HiresLoadSettings, SmoothingSettings]:
    return HiresLoadSettings(seed=ASSUMED_SEED), SmoothingSettings()


def effective(
    block: dict | None,
) -> tuple[HiresLoadSettings, SmoothingSettings, bool] | None:
    """``(load, smoothing, assumed)``: the stored block's settings, or the seed-1 defaults (assumed) while none is
    stored; None for a stored block that does not validate (a run never reads current from it)."""
    if block is None:
        return (*defaults(), True)
    parsed = parse(block)
    return None if parsed is None else (*parsed, False)


def project_settings(project_dir) -> tuple[HiresLoadSettings, SmoothingSettings] | None:
    """The effective settings a run must have been made from, or None (see `effective`)."""
    out = effective(stored_block(project_dir))
    return None if out is None else out[:2]


def for_run(project_dir) -> tuple[HiresLoadSettings, SmoothingSettings, bool]:
    """The effective settings a Generate runs with; read only. A stored block that no longer validates is
    `StoredSettingsInvalid`: it is kept for the user to fix, never replaced by the defaults."""
    block = stored_block(project_dir)
    out = effective(block)
    if out is None:
        raise _refusal(block)
    return out


def _encode(
    load: HiresLoadSettings, smoothing: SmoothingSettings, assumed: bool
) -> dict:
    smooth = smoothing.model_dump(mode="json")
    if (
        smooth["torsional_shaping"] is True
    ):  # DC 08: the default stays unstored, so stored blocks keep their bytes
        del smooth["torsional_shaping"]
    return {
        "load": load.model_dump(mode="json"),
        "smoothing": smooth,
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


def _bounds(model) -> dict:
    """Per field, the bounds the model's JSON schema states (``minimum``/``exclusiveMinimum``/... and ``enum``)."""
    keys = ("minimum", "exclusiveMinimum", "maximum", "exclusiveMaximum", "enum")
    out = {}
    for name, prop in model.model_json_schema()["properties"].items():
        options = prop.get("anyOf", [prop])
        row = {k: o[k] for o in options for k in keys if k in o}
        row["nullable"] = any(o.get("type") == "null" for o in options)
        if any(o.get("type") == "boolean" for o in options):
            row["boolean"] = (
                True  # DC 08: the form shows a toggle (``torsional_shaping``)
            )
        out[name] = row
    return out


def _has_bands(project_dir) -> bool:
    """Whether the campus's grid study gives torsional bands (DC 08): the toggle is shown only then; unreadable
    bands read as present, so the user can still see and set it."""
    from services.solver.torsional_bands import read_bands

    bands, _ = read_bands(project_dir)
    return bands is None or bool(bands)


def settings_view(project_dir, spec) -> dict:
    """What the Expert form reads: the effective settings (``assumed`` while they are the seed-1 defaults, nothing
    stored), the revision to save against, the defaults, each field's bounds, and the spec's workload terms (read
    only here; the load form edits them). A stored block that does not validate reads ``load``/``smoothing``
    null with ``stored_invalid`` true, and ``stored`` then holds that block's own ``load`` and ``smoothing`` as
    stored (never the defaults), for the editor to repair; ``stored`` is null otherwise."""
    block = stored_block(project_dir)
    eff = effective(block)
    return {
        "revision": revision(block),
        "load": eff[0].model_dump(mode="json") if eff else None,
        "smoothing": eff[1].model_dump(mode="json") if eff else None,
        "assumed": bool(eff and eff[2]),
        "torsional_bands": _has_bands(project_dir),
        "stored_invalid": eff is None,
        "stored": None
        if eff is not None
        else {
            k: block[k] if isinstance(block.get(k), dict) else None
            for k in ("load", "smoothing")
        },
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
