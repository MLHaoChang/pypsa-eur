"""Pin the two backend constants the frontend repeats by hand (AS-10 follow-up).

The frontend literals are read tolerantly: a formatter may add a semicolon, a type
annotation, `export`, double quotes, a trailing comma or line breaks, and none of
that changes the value. A changed value still fails.
"""

import re
from pathlib import Path

from models.design_intent import BACKUP_AUTONOMY_DEFAULT_H
from models.energy_hub import EH_IMPORT_ROLES

PAGES = Path(__file__).resolve().parents[2] / "frontend" / "src" / "pages"

_AUTONOMY = re.compile(
    r"\bconst\s+AUTONOMY_DEFAULT_H\s*(?::\s*number\s*)?=\s*"
    r"([0-9][0-9_]*(?:\.[0-9_]+)?)\s*(?:as\s+const\s*)?;?"
)
_ROLES = re.compile(r"\bconst\s+IMPORT_ROLES\s*(?::[^=\n]*)?=\s*\[([^\]]*)\]")
_STRING = re.compile(r"""(['"`])(.*?)\1""")
_COMMENT = re.compile(r"//[^\n]*|/\*.*?\*/", re.S)


def frontend_autonomy_default(src: str) -> float | None:
    m = _AUTONOMY.search(src)
    return float(m.group(1).replace("_", "")) if m else None


def frontend_import_roles(src: str) -> list[str] | None:
    m = _ROLES.search(src)
    if not m:
        return None
    return [v for _, v in _STRING.findall(_COMMENT.sub("", m.group(1)))]


def test_frontend_autonomy_default_matches_backend():
    src = (PAGES / "IntentComparisonSection.tsx").read_text(encoding="utf-8")
    value = frontend_autonomy_default(src)
    assert value is not None, (
        "AUTONOMY_DEFAULT_H not found in IntentComparisonSection.tsx"
    )
    assert value == BACKUP_AUTONOMY_DEFAULT_H


def test_frontend_import_roles_match_backend():
    src = (PAGES / "intentDefaults.ts").read_text(encoding="utf-8")
    roles = frontend_import_roles(src)
    assert roles is not None, "IMPORT_ROLES not found in intentDefaults.ts"
    assert roles == list(EH_IMPORT_ROLES)


def test_the_readers_survive_a_reformat_and_still_see_a_changed_value():
    assert (
        frontend_autonomy_default("export const AUTONOMY_DEFAULT_H: number = 4;\n") == 4
    )
    assert frontend_autonomy_default("const AUTONOMY_DEFAULT_H = 4.5 // h\n") == 4.5
    assert frontend_autonomy_default("const AUTONOMY_DEFAULT_H = 5\n") == 5
    assert frontend_autonomy_default("const OTHER = 4\n") is None
    spread = 'const IMPORT_ROLES = [\n  "grid_import", // a\n  "eh_import",\n  "import",\n]\n'
    assert frontend_import_roles(spread) == ["grid_import", "eh_import", "import"]
    assert frontend_import_roles("const IMPORT_ROLES: string[] = ['a']") == ["a"]
    assert frontend_import_roles(
        "const IMPORT_ROLES = ['grid_import', 'x', 'import']"
    ) != list(EH_IMPORT_ROLES)


_REASONS_BLOCK = re.compile(r"const\s+REASONS\s*:[^=]*=\s*\{(.*?)\n\}", re.S)
_REASON_ROW = re.compile(r"""(\w+)\s*:\s*(['"])(.*?)\2\s*,""")
_REASON_FRAME = re.compile(
    r"return\s+`Not established: \$\{\(code && REASONS\[code\]\) \|\| '([^']*)'\}\.`"
)


def frontend_party_reasons(src: str) -> dict[str, str] | None:
    """`REASONS` of PartyNpv.tsx as a dict; None when the block is not found."""
    block = _REASONS_BLOCK.search(_COMMENT.sub("", src))
    if not block:
        return None
    return {k: v for k, _q, v in _REASON_ROW.findall(block.group(1))}


def test_party_reason_words_match_the_workbook_and_chat_rows():
    """One cause sentence per reason across UI, chat and workbook (rule ah)."""
    from services.results_workbook import party_scenarios as P

    src = (PAGES / "results" / "investment" / "PartyNpv.tsx").read_text(
        encoding="utf-8"
    )
    assert frontend_party_reasons(src) == P._REASONS
    assert _REASON_FRAME.search(src), "the 'Not established: …' frame changed"
    assert _REASON_FRAME.search(src).group(1) == P._NO_REASON_WORDS


def test_the_party_reason_reader_sees_a_changed_word():
    assert frontend_party_reasons(
        "const REASONS: Record<string, string> = {\n  a_b: 'x y',\n  c: \"it's z\",\n}\n"
    ) == {"a_b": "x y", "c": "it's z"}
    assert frontend_party_reasons("const OTHER = {}") is None
