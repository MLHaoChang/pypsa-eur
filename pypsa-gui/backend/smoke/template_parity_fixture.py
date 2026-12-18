"""
Write or check `frontend/src/test/fixtures/templateParity.generated.json`
(spec expert-catalogue §10.1 "Mode parity").

The frontend mode-parity test renders every template asset's fields in Guided
(the field drawer) and in Expert (the Properties panel) and compares them. It
needs each template's assets as built, the asset schema the panel reads, and the
Parameter catalogue: this script writes all three from the backend, so the test
reads the shipped templates, not a hand-kept copy. `--check` (the default) exits
1 when the file is stale; `tests/test_template_parity_fixture.py` runs it.
"""

from __future__ import annotations

import importlib.util
import json
import math
import pathlib
import sys

BACKEND = pathlib.Path(__file__).resolve().parents[1]
TARGET = (
    BACKEND.parent
    / "frontend"
    / "src"
    / "test"
    / "fixtures"
    / "templateParity.generated.json"
)
TEMPLATES = BACKEND / "project_templates" / "eh_templates.py"

# The asset classes a template builds that the field drawer and the panel edit.
CLASSES = (
    "Bus",
    "Generator",
    "Link",
    "Load",
    "StorageUnit",
    "Store",
    "Line",
    "Transformer",
)


def _templates_module():
    spec = importlib.util.spec_from_file_location("_eh_templates_parity", TEMPLATES)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _plain(v):
    """A JSON value as the network API sends it: a non-finite number is left out (null)."""
    if hasattr(v, "item"):
        v = v.item()
    if isinstance(v, float) and not math.isfinite(v):
        return None
    if isinstance(v, (bool, int, float, str)) or v is None:
        return v
    return str(v)


def render() -> str:
    if str(BACKEND) not in sys.path:
        sys.path.insert(0, str(BACKEND))
    from services.asset_schema import catalogue as C
    from services.asset_schema import fields as F

    mod = _templates_module()
    schemas = {cls: F.schema_payload(cls) for cls in CLASSES}
    keys = {
        cls: [f["key"] for g in s["groups"] for f in g["fields"]]
        for cls, s in schemas.items()
    }
    templates: dict[str, list[dict]] = {}
    for tid in sorted(mod.BUILDERS):
        n = mod.BUILDERS[tid]()
        assets = []
        for cls in CLASSES:
            static = n.components[cls].static
            for name in sorted(static.index):
                row = static.loc[name]
                values = {k: _plain(row[k]) for k in keys[cls] if k in static.columns}
                values["name"] = name
                assets.append({"component": cls, "name": name, "values": values})
        templates[tid] = assets
    cat = C.payload()
    cat = {**cat, "entries": [e for e in cat["entries"] if e["scope"] in CLASSES]}
    out = {"catalogue": cat, "schemas": schemas, "templates": templates}
    return json.dumps(out, indent=1, ensure_ascii=False, sort_keys=True) + "\n"


def main(argv: list[str]) -> int:
    text = render()
    if "--write" in argv:
        TARGET.parent.mkdir(parents=True, exist_ok=True)
        TARGET.write_text(text, encoding="utf-8")
        return 0
    if not TARGET.is_file() or TARGET.read_text("utf-8") != text:
        print(
            f"{TARGET.name} is stale: run python smoke/template_parity_fixture.py --write",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
