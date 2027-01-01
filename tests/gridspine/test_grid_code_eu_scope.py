"""
The EU profile says whom its limits bind (library review G3, G4).

Regulation (EU) 2016/1388 Art. 3(1) binds new transmission-connected sites, and
Regulation (EU) 2016/631 Art. 3(2)(d) leaves storage out. A user sees a row's
``clause`` beside its verdict, never the profile's ``notes``, so the sentence
stands in each clause it concerns. No limit value moves.
"""

import pytest

from gridspine.templates.grid_codes import load_grid_code

SCOPE = (
    "the DCC binds new sites connected to the transmission system (Art. 3(1)); on a distribution grid the "
    "value is indicative and the national rule decides"
)
#: Where a limit rests on the RfG too, the sentence above is the demand side only (second pass, #3604).
RFG_FREQUENCY = "; that is the demand side: the RfG binds generating modules from type A on any grid (Art. 13(1)(a))"
RFG_VOLTAGE = "; that is the demand side: the RfG binds type D generating modules on any grid (Art. 16(2)(a))"
STORAGE = (
    "for PV; the RfG leaves storage out (Art. 3(2)(d), except pump storage), so for the battery the national "
    "rule decides and this is the nearest analogue"
)


@pytest.fixture(scope="module")
def eu():
    return load_grid_code("eu_rfg_dcc_ce", raw=True)


def _dynamic(eu):
    return {r["id"]: r for r in eu["dynamic_requirements"]}


def test_every_limit_that_rests_on_the_dcc_says_whom_it_binds(eu):
    dcc = [
        eu["q_range_demand"],
        *eu["voltage_bands"][1:],
        _dynamic(eu)["frequency_ranges"],
    ]
    assert len(dcc) == 4
    ends = [SCOPE, SCOPE + RFG_VOLTAGE, SCOPE + RFG_VOLTAGE, SCOPE + RFG_FREQUENCY]
    for lim, end in zip(dcc, ends):
        assert "DCC" in lim["clause"] and lim["clause"].endswith(end), lim["clause"]
        assert ("RfG" in lim["clause"]) == (end != SCOPE), lim["clause"]
        assert lim["source"] == "code"


def test_the_assumed_band_below_110_kv_is_left_alone(eu):
    low = eu["voltage_bands"][0]
    assert low["source"] == "assumed" and SCOPE not in low["clause"]


def test_the_rfg_rows_for_inverters_say_that_storage_is_left_out(eu):
    rows = _dynamic(eu)
    for rid in ("rocof", "frt", "lfsm_o"):
        assert rows[rid]["applies_to"] == "ibr" and rows[rid]["clause"].endswith(
            STORAGE
        ), rid
    assert (
        STORAGE not in rows["frequency_ranges"]["clause"]
    )  # generating modules only: no battery claim


def test_no_limit_value_moved(eu):
    assert eu["q_range_demand"]["value"] == 0.48
    assert [(b["v_min"], b["v_max"]) for b in eu["voltage_bands"]] == [
        (0.90, 1.10),
        (0.90, 1.118),
        (0.90, 1.05),
    ]
    assert _dynamic(eu)["frequency_ranges"]["value"] == (
        "49.0-51.0 Hz unlimited; 47.5-48.5 Hz and 48.5-49.0 Hz for TSO-specified times (at least 30 min at "
        "47.5-48.5 Hz); 51.0-51.5 Hz 30 min (Continental Europe)"
    )


def test_the_notes_hold_the_full_text_of_both_articles(eu):
    for words in (
        "Art. 3(1)",
        "new transmission-connected demand",
        "Art. 3(2)(d)",
        "pump-storage",
    ):
        assert words in eu["notes"], words
