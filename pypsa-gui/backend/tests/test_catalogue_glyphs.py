"""Every asset type's glyph is in the closed glyph set (expert-catalogue spec §5.2).

The frontend draws the set in `frontend/src/canvas/glyphs/` and lists its ids in
`glyphIds.json` (its own test pins GLYPHS to that list); this pins the
catalogue to the same list, so a type naming a glyph nobody draws fails here.
"""

import json

from services.asset_schema.asset_types import ASSET_TYPES
from tests.test_packaging_requirements import BACKEND

GLYPH_IDS = BACKEND.parent / "frontend" / "src" / "canvas" / "glyphs" / "glyphIds.json"


def test_every_asset_type_glyph_is_drawn():
    ids = set(json.loads(GLYPH_IDS.read_text("utf-8"))["ids"])
    named = [
        (t.id, view, g)
        for t in ASSET_TYPES
        for view, g in [
            ("icon", t.icon),
            *((v, t.symbols.get(v)) for v in ("sld", "map")),
        ]
        if g is not None
    ]
    # A floor, so an empty catalogue or glyph list cannot pass vacuously: every
    # type names an icon, and the set has more glyphs than the palette alone.
    assert len(ASSET_TYPES) >= 20 and len(ids) >= 20
    assert all(t.icon for t in ASSET_TYPES)
    assert len(named) >= len(ASSET_TYPES)
    missing = [f"{tid}: {view} {g}" for tid, view, g in named if g not in ids]
    assert missing == []
