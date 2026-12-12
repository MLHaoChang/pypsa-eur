"""DC 05b: the optional hall / PDU / rack breakdown is reported beside the IT load."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from models.flex_archetypes import DataCentreLoadSpec
from services import dc_load_profile
from services.dc_rack_breakdown import breakdown_rows

BASE = {
    "pue_at_design": 1.3,
    "redundancy": "2N",
    "critical_share": 0.75,
    "curtailable_share": 0.0,
}


def make(phases, racks=None):
    return DataCentreLoadSpec.model_validate(
        {**BASE, "phases": phases, **({} if racks is None else {"racks": racks})}
    )


def test_spec_without_breakdown_dumps_without_the_key():
    s = make([{"cod": "2027-01-01", "it_mw": 10.0, "rack_kw": 50.0}])
    assert "racks" not in json.dumps(s.model_dump(mode="json"))
    assert breakdown_rows(s) == []
    assert "rack_breakdown" not in dc_load_profile.dynamic_envelope(s)["phases"][0]
    assert not any(
        r["item"].startswith("hall") for r in dc_load_profile.ledger(s, None)
    )


def test_counts_times_kw_match_within_ten_percent_no_note():
    s = make(
        [{"cod": "2027-01-01", "it_mw": 10.0}],
        [{"halls": 2, "pdus_per_hall": 5, "racks_per_pdu": 10, "kw_per_rack": 100}],
    )
    (r,) = breakdown_rows(s)
    assert (
        r["racks"] == 100
        and r["pdus"] == 10
        and r["derived_it_mw"] == pytest.approx(10.0)
    )
    assert r["kw_per_pdu"] == 1000 and r["kw_per_hall"] == 5000 and r["note"] is None
    assert (
        dc_load_profile.dynamic_envelope(s)["phases"][0]["rack_breakdown"]["racks"]
        == 100
    )


def test_mismatch_beyond_ten_percent_notes_and_typed_it_wins():
    s = make(
        [{"cod": "2027-01-01", "it_mw": 10.0}],
        [{"halls": 1, "pdus_per_hall": 5, "racks_per_pdu": 10, "kw_per_rack": 100}],
    )
    (r,) = breakdown_rows(s)
    assert r["note"] and "typed IT is used" in r["note"]
    assert s.phases[0].it_mw == 10.0


def test_kw_per_rack_falls_back_to_the_phase_rack_kw():
    s = make(
        [{"cod": "2027-01-01", "it_mw": 10.0, "rack_kw": 100.0}],
        [{"halls": 2, "pdus_per_hall": 5, "racks_per_pdu": 10}],
    )
    assert breakdown_rows(s)[0]["kw_per_rack"] == 100.0
    s2 = make(
        [{"cod": "2027-01-01", "it_mw": 10.0}],
        [{"halls": 2, "pdus_per_hall": 5, "racks_per_pdu": 10}],
    )
    r = breakdown_rows(s2)[0]
    assert r["derived_it_mw"] is None and "no kW per rack" in r["note"]


@pytest.mark.parametrize(
    "bad",
    [{"halls": 0}, {"racks_per_pdu": 1.5}, {"kw_per_rack": True}, {"kw_per_rack": -1}],
)
def test_bad_counts_are_refused(bad):
    racks = {"halls": 1, "pdus_per_hall": 1, "racks_per_pdu": 1, **bad}
    with pytest.raises(ValidationError):
        make([{"cod": "2027-01-01", "it_mw": 1.0}], [racks])


def test_breakdown_round_trips():
    s = make(
        [{"cod": "2027-01-01", "it_mw": 10.0}],
        [{"halls": 2, "pdus_per_hall": 5, "racks_per_pdu": 10, "kw_per_rack": 100}],
    )
    assert DataCentreLoadSpec.model_validate(s.model_dump(mode="json")) == s


def test_one_entry_per_phase_and_null_for_a_phase_without():
    phases = [
        {"cod": "2027-01-01", "it_mw": 10.0},
        {"cod": "2028-01-01", "it_mw": 20.0},
    ]
    ok = {"halls": 2, "pdus_per_hall": 5, "racks_per_pdu": 10, "kw_per_rack": 100}
    assert [r["phase"] for r in breakdown_rows(make(phases, [None, ok]))] == [2]
    with pytest.raises(ValidationError, match="one entry per phase"):
        make(phases, [ok])


def test_stored_spec_without_the_key_hashes_as_before():
    s = make([{"cod": "2027-01-01", "it_mw": 10.0}])
    assert "racks" not in s.model_dump(mode="json")
    assert "rack_breakdown" not in json.dumps(
        dc_load_profile.dynamic_envelope(s)["sources"]
    )
