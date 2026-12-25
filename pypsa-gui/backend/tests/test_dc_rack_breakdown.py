"""DC 05b: the optional hall / PDU / rack breakdown is reported beside the IT load."""

from __future__ import annotations

import hashlib
import json
import pathlib
import sys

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
    assert r["note"] and "is the one used" in r["note"]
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


# DC 05b GK A: racks feed no solve input, and a spec without them hashes as on master.
sys.path.insert(
    0, str(pathlib.Path(__file__).resolve().parents[1] / "project_templates")
)
import eh_templates as T  # noqa: E402

#: sha256 of json.dumps(meta_block(spec, None), sort_keys=True), taken on master (7dcd7db6).
MASTER_META_HASH = {
    "eh_datacenter": "f4189ab55351d7bcaf0c1d3acb41ee6a877bb5904ee2e79649d4ddb37e9ab14f",
    "eh_datacenter_staged": "5f7d2d09d703eeed65df64a73cdc58b0f7c3796fc31ba07792513bebacab5bc2",
}


@pytest.mark.parametrize("tid", sorted(MASTER_META_HASH))
def test_spec_without_racks_has_the_master_meta_block(tid):
    # The share the template had then (E6-04 made it follow the IT load).
    meta = dc_load_profile.meta_block(
        T.dc_load_spec(tid, {"critical_share": 0.75}), None
    )
    digest = hashlib.sha256(
        json.dumps(meta, sort_keys=True, default=str).encode()
    ).hexdigest()
    assert digest == MASTER_META_HASH[tid]


@pytest.mark.parametrize("tid", ["eh_datacenter", "eh_datacenter_staged"])
def test_racks_leave_fingerprint_and_investment_digest_unchanged(tmp_path, tid):
    from types import SimpleNamespace

    from services.finance.investment_case_runner import assumptions_digest
    from services.workflow_tools import _network_input_fingerprint

    n_ph = len(T.dc_load_spec(tid, {}).phases)
    racks = [
        {"halls": 2, "pdus_per_hall": 5, "racks_per_pdu": 10, "kw_per_rack": 100}
    ] * n_ph
    out = []
    for where, raw in (("a", {"racks": racks}), ("b", {})):
        s = T.dc_load_spec(tid, raw)
        T.write_sidecars(tmp_path / where, tid, load_spec=s)
        fp = _network_input_fingerprint(
            SimpleNamespace(
                network=T.BUILDERS[tid](load_spec=s),
                solver_state={"solver_config": T.solver_config(tid)},
                user_ts={},
                storage_dir=str(tmp_path),
            )
        )
        cfg = json.loads((tmp_path / where / T.SOLVER_FILE).read_text())
        rest = {k: v for k, v in cfg.items() if k not in ("finance", "commercial")}
        out.append(
            (
                fp,
                assumptions_digest(
                    finance=cfg.get("finance"),
                    commercial=cfg.get("commercial"),
                    dispatch=None,
                    packs={},
                    solver=rest,
                )[0],
            )
        )
    assert out[0] == out[1]


# DC 05b GK A (53): the ledger row, the 10 % boundary and the creation-only rule.
def test_ledger_row_text_and_note_are_pinned():
    s = make(
        [{"cod": "2027-01-01", "it_mw": 10.0}],
        [{"halls": 1, "pdus_per_hall": 5, "racks_per_pdu": 10, "kw_per_rack": 100}],
    )
    (row,) = [
        r
        for r in dc_load_profile.ledger(s, None)
        if r["item"] == "hall / PDU / rack breakdown"
    ]
    assert row["value"] == "phase 1: 1 hall × 5 PDUs × 10 racks × 100 kW = 5 MW"
    assert row["note"] == dc_load_profile._ROW_NOTES["rack_breakdown"]
    assert "typed IT MW wins" in row["note"] and row["source"] == "assumed"


@pytest.mark.parametrize(
    ("kw", "noted"), [(110.0, False), (110.5, True), (90.0, False), (89.5, True)]
)
def test_the_note_starts_beyond_exactly_ten_percent(kw, noted):
    s = make(
        [{"cod": "2027-01-01", "it_mw": 10.0}],
        [{"halls": 1, "pdus_per_hall": 10, "racks_per_pdu": 10, "kw_per_rack": kw}],
    )
    assert (breakdown_rows(s)[0]["note"] is not None) is noted


def test_racks_cannot_change_after_creation():
    from services.dc_load_update import PATCH_KEYS, DcLoadUpdateError, update_dc_load

    assert "racks" not in PATCH_KEYS
    patch = {"racks": [{"halls": 1, "pdus_per_hall": 1, "racks_per_pdu": 1}]}
    with pytest.raises(DcLoadUpdateError, match="not racks") as exc:
        update_dc_load("unused", None, patch, None)
    assert exc.value.field == "racks"
