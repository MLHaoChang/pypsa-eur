"""Business-case 20: the investment case's skipped-section notes and pipeline
note are plain words, with no phase codes (RAW-NAMES-1), and rewording them
leaves every stored report current: the notes feed no hash or digest
(GK B (80) condition 9)."""

from __future__ import annotations

import re

from services.finance import report as R
from services.finance.investment_case_runner import staleness

PHASE = re.compile(r"\bP\d")

# The notes as they read before business-case 20.
OLD_NOTES = {
    "design": "P5+: the design solve is not part of the single-owner finance run (IC P4)",
    "commercial": "P5+: the commercial summary joins the report in P7 (IC P4 values the "
    "stored ledger only)",
    "dispatch_modes": "P5+: perfect-foresight vs realistic dispatch is not valued in P4",
    "tax_equity": "P7: tax-equity structures are not modelled in P4",
    "uncertainty": "P6: uncertainty is not modelled in P4",
}


def _report() -> dict:
    return R.refused_finance_report("x", assumptions_hash="hash0001").model_dump(
        mode="json"
    )


def test_the_notes_carry_no_phase_codes():
    notes = [*R._SKIPPED_NOTES.values()]
    pl = R._pipeline(finance="run").model_dump(mode="json")
    notes += [v.get("note") or "" for v in pl.values() if isinstance(v, dict)]
    assert notes and not [n for n in notes if PHASE.search(n)], notes
    assert set(R._SKIPPED_NOTES) == set(OLD_NOTES)


def test_the_uncertainty_note_names_the_sensitivities_and_what_is_not_modelled():
    note = R._SKIPPED_NOTES["uncertainty"]
    assert note.startswith("Sensitivities only")
    assert "Price paths, weather years and probabilities are not modelled" in note


def test_rewording_the_notes_changes_no_hash_and_no_staleness(monkeypatch):
    new = _report()
    monkeypatch.setattr(R, "_SKIPPED_NOTES", OLD_NOTES)
    old = _report()
    assert (
        old["sections"]["uncertainty"]["note"] != new["sections"]["uncertainty"]["note"]
    )
    strip = lambda r: {  # noqa: E731
        **r,
        "sections": {k: {**v, "note": None} for k, v in r["sections"].items()},
    }
    assert strip(old) == strip(new)
    assert old["assumptions_hash"] == new["assumptions_hash"] == "hash0001"
    for current in (("hash0001", {"finance": "a"}), ("other", {"finance": "b"})):
        assert staleness(old, current) == staleness(new, current)
