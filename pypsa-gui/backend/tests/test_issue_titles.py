"""Every preflight code the validator can raise has a plain title (UX assessment
Q8). Reads the validator source, so a new code without a title fails here
instead of shipping as a raw identifier. Ported from the frontend's
``issueTitles.test.ts`` when the titles moved to the server."""

import pathlib
import re

from services import flow_sections as F
from services.issue_titles import ISSUE_TITLES, issue_title
from services.validation_service import Issue

SRC = pathlib.Path(__file__).parent.parent / "services" / "validation_service.py"


def _backend_codes() -> list[str]:
    text = SRC.read_text(encoding="utf8")
    return sorted(
        set(re.findall(r"_(?:err|warn|info)\(\s*\"([a-z][a-z0-9_]+)\"", text))
    )


def test_the_code_scan_finds_the_codes():
    assert len(_backend_codes()) > 50


def test_every_code_the_flow_files_has_a_title():
    """``CODE_SECTION`` is the complete list of validator codes (the modules
    that emit their own, such as the solver's fixed sizes, are in it too)."""
    assert [c for c in sorted(F.CODE_SECTION) if c not in ISSUE_TITLES] == []


def test_every_literal_validation_code_has_a_title():
    assert [c for c in _backend_codes() if c not in ISSUE_TITLES] == []


def test_titles_are_plain_words_not_identifiers():
    for code, title in ISSUE_TITLES.items():
        assert "_" not in title, code
        assert title[0] == title[0].upper(), code


def test_an_unknown_code_reads_as_a_sentence():
    assert issue_title("brand_new_check") == "Brand new check"


def test_a_validation_issue_serialises_with_its_title():
    d = Issue(
        "error", "bus_v_nom_invalid", "Bus", "b", "v_nom must be > 0 (got 0)."
    ).to_dict()
    assert d["title"] == "Bus voltage must be positive"
    assert d["message"].startswith("v_nom")


def test_every_cycling_code_has_a_title():
    """The engine preflight's own codes reach the readiness list too (template-e2e 14:
    the IPP template showed "Commercial.arbitrage loop via storage")."""
    from services.commercial.preflight import CYCLING_CODES

    assert [c for c in CYCLING_CODES if c not in ISSUE_TITLES] == []
    assert issue_title("commercial.arbitrage_loop_via_storage") == issue_title(
        "tariff_export_exceeds_import_via_storage"
    )


def test_the_titled_commercial_codes_are_exactly_the_engines():
    """GK B2 (3): every `commercial.*` id the engine's commercial checks can raise has a
    title, and no title names an id they no longer raise; a new id fails here instead
    of reaching the readiness list as a raw identifier."""
    src = pathlib.Path(__file__).parent.parent / "services" / "commercial"
    raised = set()
    for f in src.glob("*.py"):
        raised |= set(
            re.findall(
                r"\"(commercial\.[a-z][a-z0-9_]+)\"", f.read_text(encoding="utf8")
            )
        )
    assert len(raised) > 15
    assert {c for c in ISSUE_TITLES if c.startswith("commercial.")} == raised
