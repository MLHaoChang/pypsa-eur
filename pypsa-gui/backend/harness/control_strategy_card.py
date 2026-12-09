"""
The edit card of ``campus_apply_control_strategy`` (DC 12 slice 12b): one card
for the copilot and the Controls panel, as the GFM settings' card
(``edit_card._gfm_preview``). Its rows are the apply's changes, recomputed on
the server; its binding is what the rows come from (``control_strategy.
fingerprint``: the campus file, the island sidecar, the strength table and the
profile), so a card made before any of them changed is no longer current.
"""
from __future__ import annotations

from harness import edit_card as ec


def _preview(args: dict) -> list[dict]:
    from services import control_strategy as cst

    return ec._campus(args, cst.card_rows)


def _readback(args: dict, rows: list[dict]) -> list:
    from services import control_strategy as cst

    return ec._campus(args, lambda project: cst.card_readback(project, rows))


def _binding(args: dict) -> dict:
    from services import control_strategy as cst

    return ec._campus(args, cst.fingerprint)


# Section 5: the Controls block of each converter-coupled asset (card-workspaces.md §3.3).
ec.register("campus_apply_control_strategy", ec.Adapter("settings_edit", _preview, _readback,
                                                        section_id="assets", binding=_binding))
