"""
Write or check `frontend/src/pages/commercial/fieldTags.generated.json`: section 7's
field tags (`services/commercial/field_tags.py`) as the frontend reads them, so the
shell places and collapses its editors from the backend's one declaration, never a
hand-kept TypeScript copy. `--check` (the default) exits 1 when the file is stale;
`tests/test_commercial_field_tags.py` runs it.
"""

from __future__ import annotations

import json
import pathlib
import sys

BACKEND = pathlib.Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

TARGET = (
    BACKEND.parent
    / "frontend"
    / "src"
    / "pages"
    / "commercial"
    / "fieldTags.generated.json"
)


def render() -> str:
    from services.commercial import field_tags as FT

    out = {
        model: {name: {"cls": tag.cls, "home": tag.home} for name, tag in tags.items()}
        for model, tags in FT.TAGS_BY_NAME.items()
    }
    return json.dumps(out, indent=1, sort_keys=True) + "\n"


def main(argv: list[str]) -> int:
    text = render()
    if "--write" in argv:
        TARGET.parent.mkdir(parents=True, exist_ok=True)
        TARGET.write_text(text, encoding="utf-8")
        return 0
    if not TARGET.is_file() or TARGET.read_text("utf-8") != text:
        print(
            f"{TARGET.name} is stale: run python smoke/field_tags_fixture.py --write",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
