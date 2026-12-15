"""
Business-case presets: pre-filled lines per template (BC-ALL slice 07).

Spec: .scratch/business-case/spec.md §4 ("A preset is just pre-filled lines"), §6.1, §6.2;
GK B plan GO for slice 07 (P1–P12, 2026-11-12).

A preset is a versioned data file `project_templates/business_case_presets/<id>.json`:
rows with every column the user would type, revenue prices empty (a `hint` beside them,
never a value), cost columns named in `default_keys` with their pack unit in
`default_units`, and the revenue rows' `preset_rule`. `preset()` copies the rows and fills
the cost defaults from the pack the file pins, marked `assumed`; nothing about a preset is
special at run time except its `preset_rule`. `offered_rows()` lists the "add line"
picker's one-click starts (§6.1).

Files are read on call, never at import, so a broken file cannot stop the app (P7).
"""

from __future__ import annotations

import copy
import json
import pathlib
import re
from typing import TYPE_CHECKING, Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from models.business_case import (
    QUANTITY_SOURCE_PATTERN,
    BusinessCaseInputs,
    CaseDefault,
    LineItem,
    Unit,
)

if TYPE_CHECKING:
    from services.library.defaults_pack.loader import DefaultsPack

PRESETS_DIR = (
    pathlib.Path(__file__).resolve().parents[2]
    / "project_templates"
    / "business_case_presets"
)
#: The version each preset file must carry; a bump is a new file version (G-C6 hashes
#: `preset_id@version`).
VERSIONS: dict[str, str] = {
    "eh_ammonia_staged": "1",
    "eh_concentrator_staged": "1",
    "eh_datacenter": "1",
    "eh_h2_hub": "1",
    "eh_h2_hub_staged": "1",
    "eh_ipp_hybrid": "1",
    "eh_microgrid": "1",
    "eh_site": "1",
}

_FORBID = ConfigDict(extra="forbid", allow_inf_nan=False)
#: `<pack id>@<version>:sha256:<hex>`, the defaults pack's stamp.
_STAMP = re.compile(r"^[a-z_]+@(?P<version>[0-9A-Za-z_.+\-]+):sha256:[0-9a-f]{64}$")


class PresetInvalid(ValueError):
    """A preset file that does not match its schema, name, version or pack pin."""


class Variant(BaseModel):
    model_config = _FORBID

    label: str = Field(min_length=1)
    lines: list[LineItem] = Field(min_length=1)
    #: kW per GPU the variant's GPU-hour line needs (coherence 19 AC3), with its source;
    #: the stored config checks it as any other kW per GPU (`config_or_422`, GK B P1).
    kw_per_gpu: CaseDefault | None = None


class OfferedRow(BaseModel):
    """One "add line" start (§6.1): the line to copy, the units and quantity sources the
    picker may switch it to."""

    model_config = _FORBID

    label: str = Field(min_length=1)
    units: list[Unit] = Field(min_length=1)
    # `linked:capacity` is a picker token (a capacity to choose); a full linked id is valid too.
    sources: list[
        Literal["linked:capacity"]
        | Annotated[str, Field(pattern=QUANTITY_SOURCE_PATTERN)]
    ]
    line: LineItem


class PresetFile(BaseModel):
    model_config = _FORBID

    id: str
    version: str
    pack: str = Field(min_length=1)  # the pinned pack's stamp: id, version and hash
    templates: list[str] = Field(min_length=1)
    variants: dict[str, Variant]
    offered: list[OfferedRow]


def _files(directory: pathlib.Path) -> list[pathlib.Path]:
    return sorted(directory.glob("*.json"))


def load(path: pathlib.Path) -> PresetFile:
    """One preset file, checked: schema, its name, its version and its pack pin (P7)."""
    try:
        f = PresetFile.model_validate_json(path.read_text(encoding="utf-8"))
    except (ValidationError, json.JSONDecodeError) as exc:
        raise PresetInvalid(f"{path.name}: {exc}") from exc
    if f.id != path.stem:
        raise PresetInvalid(f"{path.name}: id '{f.id}' is not the file name")
    if VERSIONS.get(f.id) != f.version:
        raise PresetInvalid(
            f"{path.name}: version '{f.version}' is not '{VERSIONS.get(f.id)}'"
        )
    for off in f.offered:
        if off.line.unit not in off.units:
            raise PresetInvalid(
                f"{path.name}: '{off.label}' line unit not in its units"
            )
        if off.line.quantity_source not in off.sources:
            raise PresetInvalid(
                f"{path.name}: '{off.label}' line source not in its sources"
            )
    return f


def _for_template(template_id: str, directory: pathlib.Path) -> PresetFile:
    found = [f for f in map(load, _files(directory)) if template_id in f.templates]
    if len(found) != 1:
        raise LookupError(
            f"business-case preset for '{template_id}': {len(found)} files"
        )
    return found[0]


def _pack(preset_file: PresetFile) -> DefaultsPack:
    """The pack the file pins, byte-equal by its stamp (P8)."""
    from services.library.defaults_pack.loader import load_defaults_pack

    f = preset_file
    m = _STAMP.match(f.pack)
    if m is None:
        raise PresetInvalid(f"{f.id}: pack '{f.pack}' is not a pack stamp")
    pack = load_defaults_pack(m["version"])
    if pack.stamp != f.pack:
        raise PresetInvalid(f"{f.id}: pack '{f.pack}' is now '{pack.stamp}'")
    return pack


def variants(
    template_id: str, *, directory: pathlib.Path = PRESETS_DIR
) -> dict[str, str]:
    """{variant: label} the template offers; empty for a blank table (`eh_site`)."""
    f = _for_template(template_id, directory)
    return {k: v.label for k, v in f.variants.items()}


def preset(
    template_id: str,
    variant: str | None = None,
    *,
    currency: str,
    directory: pathlib.Path = PRESETS_DIR,
) -> BusinessCaseInputs:
    """The template's pre-filled lines, cost defaults from the pinned pack as `assumed`.

    A template without variants (`eh_site`) is the blank table: no preset, no lines. A
    default in another currency is never filled (the run then refuses
    `cost_not_established`). A pack row in another unit than the row names raises
    `DefaultUnitMismatch` here; the pinned stamp check makes that a changed pack file."""
    f = _for_template(template_id, directory)
    if variant is None and not f.variants:
        return BusinessCaseInputs()
    if variant not in f.variants:
        raise LookupError(f"'{template_id}' has no business-case preset '{variant}'")
    case = BusinessCaseInputs(
        preset=f"{f.id}.{variant}@{f.version}",
        lines=[ln.model_copy(deep=True) for ln in f.variants[variant].lines],
    )
    return case.with_cost_defaults(_pack(f), currency=currency)


def kw_per_gpu(
    template_id: str, variant: str, *, directory: pathlib.Path = PRESETS_DIR
) -> CaseDefault | None:
    """The variant's assumed kW per GPU, or None when it carries none."""
    f = _for_template(template_id, directory)
    if variant not in f.variants:
        raise LookupError(f"'{template_id}' has no business-case preset '{variant}'")
    return f.variants[variant].kw_per_gpu


#: A line's stated columns that stay on a preset apply, each with its per-year cells.
_STATED = (("price", "price_by_year"), ("quantity", "quantity_by_year"))
#: What makes an old line the preset's line of the same name.
_SAME_LINE = ("kind", "unit", "quantity_source")


def _is_stated(line: dict, col: str, by_year: str) -> bool:
    """The line holds a value in `col` (or its per-year cells) that is not assumed."""
    if col in (line.get("assumed") or {}):
        return False
    return line.get(col) is not None or bool(line.get(by_year))


def keep_stated(old: dict | None, new: dict) -> dict:
    """The one rule over values a case already holds, on every apply path (coherence 19,
    GK B P2): the preset fills what is empty or assumed; a value the user stated stays.

    `old` and `new` are stored configs (JSON mode). A line of `new` whose name, kind, unit
    and quantity source match a line of `old` keeps that line's stated price (with its
    money year and per-year cells) and its stated quantity (with its per-year cells); an
    assumed column takes the preset's. An old line whose name the preset lacks stays
    unchanged, after the preset's lines in its old order, when it holds a stated value; one
    with nothing stated is dropped. A stated kW per GPU stays; an assumed or empty one
    takes the preset's, and a preset with none leaves the old one. Returns a copy."""
    out = copy.deepcopy(new)
    old = old or {}
    old_lines = (old.get("inputs") or {}).get("lines") or []
    before = {ln["name"]: ln for ln in old_lines}
    lines = (out.get("inputs") or {}).get("lines") or []
    for ln in lines:
        o = before.get(ln["name"])
        if o is None or any(o.get(k) != ln.get(k) for k in _SAME_LINE):
            continue
        for col, by_year in _STATED:
            if not _is_stated(o, col, by_year):
                continue
            ln[col] = o.get(col)
            ln[by_year] = copy.deepcopy(o.get(by_year) or {})
            (ln.get("assumed") or {}).pop(col, None)
            if col == "price":
                ln["money_year"] = o.get("money_year")
    names = {ln["name"] for ln in lines}
    left = [
        copy.deepcopy(o)
        for o in old_lines
        if o["name"] not in names
        and any(_is_stated(o, col, by_year) for col, by_year in _STATED)
    ]
    if left:
        out["inputs"] = {**(out.get("inputs") or {}), "lines": lines + left}
    stated = old.get("kw_per_gpu") is not None and not old.get("kw_per_gpu_assumed")
    if stated or out.get("kw_per_gpu") is None:
        out["kw_per_gpu"] = old.get("kw_per_gpu")
        out["kw_per_gpu_assumed"] = old.get("kw_per_gpu_assumed")
    return out


def with_finance_indexation(
    case: BusinessCaseInputs, escalation: dict[str, float]
) -> BusinessCaseInputs:
    """Each `contract` line the preset leaves without an indexation reads the finance
    inputs' rate for contracts, the `ppa` class the investment case indexes its own
    contract lines by (walk 05, GK B2 B2). A stated indexation is never overwritten; with
    no such rate the line stays empty and the run names it."""
    rate = escalation.get("ppa")
    if rate is None:
        return case
    lines = [
        ln.model_copy(update={"indexation": rate})
        if ln.escalation == "contract" and ln.indexation is None
        else ln
        for ln in case.lines
    ]
    return case.model_copy(update={"lines": lines})


def offered_rows(
    template_id: str, *, directory: pathlib.Path = PRESETS_DIR
) -> list[OfferedRow]:
    """The "add line" picker's one-click starts (§6.1); copies, so an edit stays local."""
    return [
        o.model_copy(deep=True) for o in _for_template(template_id, directory).offered
    ]


#: The template whose offered rows are the generic start for a template with no preset
#: file of its own yet (business case 14: "a template with no preset uses the generic
#: offered rows").
GENERIC = "eh_site"


def has_preset(template_id: str, *, directory: pathlib.Path = PRESETS_DIR) -> bool:
    """True when exactly one preset file names the template."""
    return sum(template_id in f.templates for f in map(load, _files(directory))) == 1


def pinned_pack(template_id: str, *, directory: pathlib.Path = PRESETS_DIR) -> str:
    """The stamp of the pack the template's preset (or the generic rows) fills from,
    checked against the pack on disk (`PresetInvalid` when it moved)."""
    owner = template_id if has_preset(template_id, directory=directory) else GENERIC
    return _pack(_for_template(owner, directory)).stamp


def offered_labels(
    template_id: str, *, directory: pathlib.Path = PRESETS_DIR
) -> list[str]:
    """The labels of the offered rows the template (or the generic site) starts from."""
    owner = template_id if has_preset(template_id, directory=directory) else GENERIC
    return [o.label for o in _for_template(owner, directory).offered]


def offered_case(
    template_id: str,
    labels: list[str],
    *,
    currency: str,
    directory: pathlib.Path = PRESETS_DIR,
) -> BusinessCaseInputs:
    """The offered rows named by `labels`, in that order, cost defaults filled from the
    pinned pack as `assumed`. A template with no preset file uses the generic rows
    (`GENERIC`). An unknown or repeated label raises LookupError naming the offered ones;
    an empty list is a LookupError too, so nothing is stored blank by mistake."""
    owner = template_id if has_preset(template_id, directory=directory) else GENERIC
    f = _for_template(owner, directory)
    by_label = {o.label: o for o in f.offered}
    unknown = [x for x in labels if x not in by_label]
    if not labels or unknown or len(set(labels)) != len(labels):
        raise LookupError(
            f"pick offered rows by label (each once): {', '.join(by_label) or 'none'}"
        )
    case = BusinessCaseInputs(
        lines=[by_label[x].line.model_copy(deep=True) for x in labels]
    )
    return case.with_cost_defaults(_pack(f), currency=currency)
