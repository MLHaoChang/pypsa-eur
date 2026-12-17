"""
DC chain 19 (PR 2): the four-stage BESS table's stage-4 inputs, read from the project.

`bess_four_stage` sizes stage 4 (the backup strings' availability) from three inputs the sizing loop carries
(`SizingInputs.backup_sizing`, `availability_target`, `string_reliability`). This module fills them for a run on
a saved project:

- ``backup_sizing``: the data-centre load spec's backup sized by `dc_backup.size_bess` on the network's own
  critical load and firm genset fleet, as `reserve_products` sizes it. A genset backup sizes nothing.
- ``availability_target`` (and ``availability_basis``, the criterion cited): the study basis's availability
  criterion (LOLE, h/yr) through the agreed metric
  (`study_chain.availability.availability_from_lole`); this module defines no metric of its own.
- ``string_reliability``: the request's own, with its labelled source (`bess_four_stage.RELIABILITY_SOURCES`).

An input that cannot be read is left out (stage 4 then reads "not sized" with its reason) and named in
``bess_input_notes``, which the table's ``notes`` carry. None of these enters a solve, a cut, a fingerprint or
a study basis: the table is an add-on (GK A F7).
"""

from __future__ import annotations

import json
import pathlib

#: The `SizingInputs` fields this module sets; a request carrying one is refused (as `xr_source` is).
SERVER_SET = (
    "backup_sizing",
    "availability_target",
    "availability_basis",
    "bess_input_notes",
)


class Stage4InputRefusal(ValueError):
    """A request that sets a server-set stage-4 input."""


def _backup_sizing(n, project_dir) -> tuple[dict | None, str | None]:
    """(the `size_bess` result or None, a note when the backup could not be read). Only the named refusals are
    caught (GK A S2); a refused or unreadable spec is never read as a genset backup."""
    import pydantic

    from project_templates import eh_templates as tpl
    from services.adequacy import dc_backup

    d = pathlib.Path(project_dir)
    try:
        tid, spec, planning = dc_backup.project_spec(d, tpl)
    except dc_backup.DcBackupError as exc:
        return None, f"stage 4: no backup strings read ({exc})"
    except pydantic.ValidationError as exc:
        return (
            None,
            f"stage 4: the project's backup setting cannot be read ({exc.error_count()} invalid fields)",
        )
    if spec.backup.mode == "genset":
        return None, None
    try:
        island = json.loads((d / "island_config.json").read_text())
    except (OSError, ValueError):
        island = None
    if not isinstance(island, dict):
        return (
            None,
            "stage 4: no backup strings read (the island settings cannot be read)",
        )
    try:
        return dc_backup.project_bess_sizing(n, island, tid, spec, planning, tpl), None
    except dc_backup.DcBackupError as exc:
        return None, f"stage 4: the backup strings cannot be sized ({exc})"


def _availability_target(project_dir) -> tuple[float | None, dict | None, str | None]:
    """(the study basis's availability target as a fraction or None, the criterion it came from, a note when it
    cannot be read)."""
    from services import study_chain
    from services.study_chain import availability as AV
    from services.study_chain import basis as B

    view = study_chain.study_basis(project_dir)
    basis = view.get("basis")
    if basis is None:
        return (
            None,
            None,
            f"stage 4: the study basis cannot be read ({view.get('problem') or 'none stored'})",
        )
    crit = (basis.get("criteria") or {}).get("availability") or {}
    lole = crit.get("value")
    if lole is None:
        return None, None, "stage 4: the study basis holds no availability target"
    unit = crit.get("unit")
    if unit != "h/yr":
        return (
            None,
            None,
            (
                f"stage 4: the study basis gives its availability target in {unit}, not h/yr"
                if unit
                else "stage 4: the study basis gives no unit for its availability target"
            ),
        )
    try:
        target = AV.availability_from_lole(float(lole))
    except (TypeError, ValueError) as exc:
        return (
            None,
            None,
            f"stage 4: the study basis's availability target cannot be read ({exc})",
        )
    cited = {
        "criterion": "availability",
        "label": B.CRITERIA["availability"]["label"],
        "value": float(lole),
        "unit": unit,
    }
    return target, cited, None


def stage4_inputs(n, project_dir, inputs: dict) -> dict:
    """`inputs` (the `SizingInputs` fields) with the stage-4 inputs filled from the project at `project_dir`
    and the network `n` it runs on. The request's `string_reliability` is kept as given (`SizingInputs` checks
    it). `inputs` is not changed; a request setting a server-set field is refused."""
    given = [k for k in SERVER_SET if k in inputs]
    if given:
        raise Stage4InputRefusal(
            f"{', '.join(given)} is not an input: it is read from the project"
        )
    sizing, backup_note = _backup_sizing(n, project_dir)
    target, cited, target_note = _availability_target(project_dir)
    return {
        **inputs,
        "backup_sizing": sizing,
        "availability_target": target,
        "availability_basis": cited,
        "bess_input_notes": [m for m in (backup_note, target_note) if m],
    }


def sources_sha256(project_dir) -> str:
    """The digest of what stage 4 reads from the project besides the network and its sidecars (which the
    comparison's own fingerprint and sidecar digests cover): the template marker's DC load spec and planning, and
    the study basis's availability criterion. A change to either makes a table built before it out of date."""
    import hashlib

    from services import study_chain
    from services.template_marker import read_marker

    meta = read_marker(project_dir)
    meta = meta if isinstance(meta, dict) else {}
    basis = study_chain.study_basis(project_dir).get("basis") or {}
    held = {
        "dc_load": meta.get("dc_load"),
        "planning": meta.get("planning"),
        "availability": (basis.get("criteria") or {}).get("availability"),
    }
    return hashlib.sha256(
        json.dumps(held, sort_keys=True, default=str).encode()
    ).hexdigest()
