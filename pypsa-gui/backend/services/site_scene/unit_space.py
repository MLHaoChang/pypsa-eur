"""The space of one unit per kind: ``unit_space.json`` and its TypeScript copy.

The 3D view builds its footprints from the generated file; after editing the
table run ``python -m services.site_scene.unit_space`` from the backend folder.
``tests/test_unit_space.py`` fails when the two differ.
"""

from __future__ import annotations

import json
from pathlib import Path

TABLE = Path(__file__).with_name("unit_space.json")
GENERATED = (
    Path(__file__).parents[3] / "frontend" / "src" / "site3d" / "unitSpace.generated.ts"
)


def table() -> dict:
    return json.loads(TABLE.read_text(encoding="utf-8"))


def view_values(row: dict, columns: dict) -> dict:
    """One row under the names the view's template uses."""
    params = {
        name: row[column]
        for column, name in columns[row["template"]].items()
        if row[column] != "not set"
    }
    free = row.get("free_space") or {}
    if "between_units_m" in free:
        params["gap"] = free["between_units_m"]
    placement = {}
    if "clearance_m" in free:
        placement["clearanceM"] = free["clearance_m"]
    if "keep_out" in free:
        placement["keepOutM"] = free["keep_out"]
    return {"params": params, "placement": placement}


def render_ts() -> str:
    data = table()
    rows = "".join(
        f"  {kind}: {json.dumps(view_values(row, data['columns']))},\n"
        for kind, row in data["kinds"].items()
    )
    return (
        "// GENERATED from backend/services/site_scene/unit_space.json by unit_space.py.\n"
        "// Do not edit: change the table and run `python -m services.site_scene.unit_space`.\n"
        "export const UNIT_SPACE = {\n"
        f"{rows}"
        "}\n"
    )


if __name__ == "__main__":
    GENERATED.write_text(render_ts(), encoding="utf-8")
