# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
GC-27: the pack read-back judges a PSS/E pack written by ``write_psse_pack``.

The writer-to-reader contract (GK A2 K5): a real pack, with the plant, read
back through ``readback.pack.judge_pack`` with hand-written result CSVs under
``results/``.
"""

import csv
import hashlib
import json
import shutil

import numpy as np
import pytest

from gridspine.handoff import psse_pack as PP
from gridspine.handoff.test_battery import PackRatings, cases_from_json
from gridspine.readback import pack as RB
from gridspine.readback.pack import judge_pack, read_manifest, status_counts
from gridspine.schema.contracts import ContractError
from tests.gridspine.test_pack import PROFILE, RATINGS
from tests.gridspine.test_psse_pack import PLANT, _write

#: every case id of the fixture's battery, written out by hand (58), in name order
HAND_IDS = [
    "f_ramp_skmax_xrmax_down",
    "f_ramp_skmax_xrmax_up",
    "f_step_skmax_xrmax_down",
    "f_step_skmax_xrmax_up",
    "fault_1ph_skmax_xrmax_v000",
    "fault_1ph_skmax_xrmax_v020",
    "fault_1ph_skmax_xrmax_v050",
    "fault_1ph_skmax_xrmin_v000",
    "fault_1ph_skmax_xrmin_v020",
    "fault_1ph_skmax_xrmin_v050",
    "fault_1ph_skmin_xrmax_v000",
    "fault_1ph_skmin_xrmax_v020",
    "fault_1ph_skmin_xrmax_v050",
    "fault_1ph_skmin_xrmin_v000",
    "fault_1ph_skmin_xrmin_v020",
    "fault_1ph_skmin_xrmin_v050",
    "fault_3ph_skmax_xrmax_v000",
    "fault_3ph_skmax_xrmax_v020",
    "fault_3ph_skmax_xrmax_v050",
    "fault_3ph_skmax_xrmin_v000",
    "fault_3ph_skmax_xrmin_v020",
    "fault_3ph_skmax_xrmin_v050",
    "fault_3ph_skmin_xrmax_v000",
    "fault_3ph_skmin_xrmax_v020",
    "fault_3ph_skmin_xrmax_v050",
    "fault_3ph_skmin_xrmin_v000",
    "fault_3ph_skmin_xrmin_v020",
    "fault_3ph_skmin_xrmin_v050",
    "flat_skmax_xrmax",
    "flat_skmax_xrmin",
    "flat_skmin_xrmax",
    "flat_skmin_xrmin",
    "p_step_skmax_xrmax_down",
    "p_step_skmax_xrmax_up",
    "p_step_skmax_xrmin_down",
    "p_step_skmax_xrmin_up",
    "p_step_skmin_xrmax_down",
    "p_step_skmin_xrmax_up",
    "p_step_skmin_xrmin_down",
    "p_step_skmin_xrmin_up",
    "phase_jump_skmin_xrmin_down",
    "phase_jump_skmin_xrmin_up",
    "q_step_skmax_xrmax_down",
    "q_step_skmax_xrmax_up",
    "q_step_skmax_xrmin_down",
    "q_step_skmax_xrmin_up",
    "q_step_skmin_xrmax_down",
    "q_step_skmin_xrmax_up",
    "q_step_skmin_xrmin_down",
    "q_step_skmin_xrmin_up",
    "v_step_skmax_xrmax_down",
    "v_step_skmax_xrmax_up",
    "v_step_skmax_xrmin_down",
    "v_step_skmax_xrmin_up",
    "v_step_skmin_xrmax_down",
    "v_step_skmin_xrmax_up",
    "v_step_skmin_xrmin_down",
    "v_step_skmin_xrmin_up",
]
PASS_ID = "fault_3ph_skmax_xrmax_v050"
TRIP_ID = "fault_3ph_skmin_xrmin_v050"
POLL_ID = "fault_3ph_skmax_xrmin_v050"
TRIP_AT = 1.3  # after clearing (1.0 + 0.15 s), inside the recovery window
CAMPUS_HASH = "c" * 64


@pytest.fixture(scope="module")
def pack(tmp_path_factory):
    """A real PSS/E pack with the plant, unrated (the caller gives the ratings)."""
    _hc, m, out = _write(tmp_path_factory.mktemp("psse"), plant=PLANT)
    return m, out


def _fault_frame(case, connected):
    """
    Literal result channels for a fault case: V at the retained voltage while
    the fault is on and 1 pu otherwise, iq injected during the fault, P at
    100 MW (1 pu of RATINGS) recovering after the clearing; ``connected`` maps
    each time to 1, 0 or None (a blank cell, a failed poll).
    """
    t = np.round(np.arange(0.0, case.t_end_s + 1e-9, 1e-3), 10)
    t0, t1 = case.t_event_s, case.t_event_s + case.params["duration_s"]
    on = (t >= t0) & (t < t1)
    p = np.where(
        t < t0, 100.0, np.where(on, 0.0, 100.0 * np.clip((t - t1) / 0.2, 0, 1))
    )
    cols = {
        "v_poc_pu": ("pu", np.where(on, case.params["v_retained_pu"], 1.0)),
        "f_hz": ("Hz", np.full_like(t, 60.0)),
        "p_poc_mw": ("MW", p),
        "q_poc_mvar": ("Mvar", np.zeros_like(t)),
        "id_pu": ("pu", np.where(on, 0.0, 1.0)),
        "iq_pu": ("pu", np.where(on, 1.2, 0.0)),
        "i_poc_pu": ("pu", np.where(on, 1.2, 1.0)),
    }
    assert list(cols) + ["connected"] == list(case.channels)
    return t, cols, [connected(x) for x in t]


def _write_csv(path, t, cols, connected):
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "time [s]",
                *(f"{n} [{u}]" for n, (u, _v) in cols.items()),
                "connected [status]",
            ]
        )
        for k, x in enumerate(t):
            s = connected[k]
            w.writerow(
                [
                    repr(float(x)),
                    *(repr(float(v[k])) for _u, v in cols.values()),
                    "" if s is None else s,
                ]
            )


def _results(out, battery):
    """The three hand-written results: a pass, a trip, a failed poll with its sidecar."""
    res = out / RB.RESULTS_DIR
    res.mkdir(exist_ok=True)
    by = {c.case_id: c for c in battery}
    _write_csv(res / f"{PASS_ID}.csv", *_fault_frame(by[PASS_ID], lambda x: 1))
    _write_csv(
        res / f"{TRIP_ID}.csv",
        *_fault_frame(by[TRIP_ID], lambda x: 0 if x >= TRIP_AT else 1),
    )
    _write_csv(
        res / f"{POLL_ID}.csv",
        *_fault_frame(by[POLL_ID], lambda x: None if abs(x - 1.2) < 1e-9 else 1),
    )
    (res / f"{POLL_ID}.status.txt").write_text(
        "t=1.2 s: not read (PoC branch: ierr=1, status=0)\n", encoding="utf-8"
    )
    return res


def _battery(out):
    return cases_from_json((out / "battery.json").read_text(encoding="utf-8"))


def _rows(case):
    return {r["check"]: r for r in case["rows"]}


@pytest.fixture(scope="module")
def judged(pack):
    m, out = pack
    _results(out, _battery(out))
    return m, out, judge_pack(out, PROFILE, RATINGS)


# --- the manifest: pack, hashes, data_hash (K1) -------------------------------------


def test_the_manifest_names_the_pack_and_hashes_every_file_with_readbacks_recipe(pack):
    m, out = pack
    assert (m["pack"], m["pack_version"]) == ("psse", "1") == (PP.PACK, PP.PACK_VERSION)
    assert m["pack_version"] in RB.KNOWN_PACKS["psse"]
    assert "battery.json" in m["files"] and "manifest.json" not in m["files"]
    assert sorted(m["files"]) == sorted(
        p.name for p in out.iterdir() if p.is_file() and p.name != "manifest.json"
    )
    for name, sha in m["files"].items():
        assert sha == RB._sha256(out / name), name
    assert m["data_hash"] == RB._files_hash(m["files"])
    assert json.loads((out / "manifest.json").read_text()) == m
    assert read_manifest(out) == m


def test_the_battery_json_is_the_battery_the_scripts_run(pack):
    m, out = pack
    battery = _battery(out)
    assert sorted(c.case_id for c in battery) == sorted(m["outputs"]) == HAND_IDS
    for c in battery:
        assert f"run_{c.case_id}.py" in m["files"]
    assert m["contract_version"] == PP.PSSE_CONTRACT_VERSION == "2"


def test_without_a_plant_there_is_no_battery_and_read_back_refuses_the_pack(tmp_path):
    _hc, m, out = _write(tmp_path)
    assert "battery.json" not in m["files"] and not (out / "battery.json").exists()
    assert m["pack"] == "psse" and m["data_hash"] == RB._files_hash(m["files"])
    with pytest.raises(ContractError, match="contract_version None"):
        read_manifest(out)


def test_the_readme_says_where_the_results_go(pack):
    _m, out = pack
    text = (out / "README.md").read_text()
    assert "## Results" in text and PP.RESULTS_NOTE in text and "`results/`" in text
    assert "- `battery.json`" in text and "- `manifest.json`" in text


# --- the writer-to-reader contract (K5) ----------------------------------------------


def test_one_judgment_per_battery_case(judged):
    _m, out, j = judged
    ids = [c["case_id"] for c in j["cases"]]
    assert ids == [c.case_id for c in _battery(out)]
    assert sorted(ids) == HAND_IDS
    assert j["header"]["pack"] == "psse" and j["header"]["pack_version"] == "1"
    assert j["header"]["extra_files"] == []
    assert all(
        c["data_hash"] == _m["data_hash"] and c["contract_version"] == "2"
        for c in j["cases"]
    )


def test_a_plant_that_stays_connected_passes(judged):
    j = judged[2]
    case = next(c for c in j["cases"] if c["case_id"] == PASS_ID)
    assert case["status"] == "pass", case
    assert _rows(case)["stays_connected"]["status"] == "pass"


def test_a_trip_fails(judged):
    j = judged[2]
    case = next(c for c in j["cases"] if c["case_id"] == TRIP_ID)
    assert case["status"] == "fail"
    assert _rows(case)["stays_connected"]["status"] == "fail"


def test_a_failed_poll_is_unknown_with_the_sidecar_reason(judged):
    j = judged[2]
    case = next(c for c in j["cases"] if c["case_id"] == POLL_ID)
    sc = _rows(case)["stays_connected"]
    assert case["status"] == sc["status"] == "unknown"
    assert "status poll failed at t=1.2" in sc["detail"]
    assert (
        f"{POLL_ID}.status.txt: t=1.2 s: not read (PoC branch: ierr=1, status=0)"
        in sc["detail"]
    )


def test_a_case_with_no_results_file_is_unknown_and_the_others_are_still_judged(judged):
    j = judged[2]
    by = {c["case_id"]: c for c in j["cases"]}
    missing = by["fault_3ph_skmin_xrmax_v050"]
    assert missing["status"] == "unknown" and missing["detail"] == "no result file"
    assert [by[i]["status"] for i in (PASS_ID, TRIP_ID, POLL_ID)] == [
        "pass",
        "fail",
        "unknown",
    ]
    assert status_counts(j) == {"pass": 1, "fail": 1, "unknown": 56}


# --- binding: the bytes are the manifest's (K3) --------------------------------------


@pytest.fixture
def fresh(tmp_path, pack):
    """A copy of the pack to tamper with."""
    import shutil

    _m, out = pack
    dst = tmp_path / "copy"
    shutil.copytree(out, dst)
    return dst


def _flip_one_byte(path):
    data = bytearray(path.read_bytes())
    data[len(data) // 2] ^= 0x01
    path.write_bytes(bytes(data))


@pytest.mark.parametrize(
    ("name", "match"),
    [
        ("TEST_HUB_h18.raw", "TEST_HUB_h18.raw's SHA-256 is not the manifest's entry"),
        ("battery.json", "battery.json's SHA-256 is not the manifest's entry"),
        (
            f"run_{PASS_ID}.py",
            f"run_{PASS_ID}.py's SHA-256 is not the manifest's entry",
        ),
        ("README.md", "README.md's SHA-256 is not the manifest's entry"),
    ],
)
def test_a_tampered_file_is_refused_by_name(fresh, name, match):
    _flip_one_byte(fresh / name)
    with pytest.raises(ContractError, match=match.replace("(", r"\(")):
        judge_pack(fresh, PROFILE, RATINGS)


def test_a_listed_file_that_is_missing_is_refused_by_name(fresh):
    (fresh / "TEST_HUB_h18.dyr").unlink()
    with pytest.raises(
        ContractError, match="TEST_HUB_h18.dyr is listed in manifest.json but missing"
    ):
        judge_pack(fresh, PROFILE, RATINGS)


@pytest.mark.parametrize(
    "name",
    [
        "../outside.txt",
        "/etc/passwd",
        "sub/../../x",
        "",
        "..\\..\\x",
        "sub/../README.md",
    ],
)
def test_a_listed_name_outside_the_pack_is_refused(fresh, name):
    m = json.loads((fresh / "manifest.json").read_text())
    m["files"][name] = "0" * 64
    (fresh / "manifest.json").write_text(json.dumps(m))
    with pytest.raises(ContractError, match="not a file inside the pack"):
        judge_pack(fresh, PROFILE, RATINGS)


@pytest.mark.parametrize(
    ("name", "why"),
    [
        ("run_extra.py", "states no system cases, but the pack holds 'run_extra.py'"),
        ("dp_peak.raw", "states no system cases, but the pack holds 'dp_peak.raw'"),
        ("x" * 256, "not a file inside the pack"),
        # an ordinary file, whatever its name begins or ends with
        ("run_notes.txt", None),
        ("tool.py", None),
        ("dp_notes.txt", None),
        ("x" * 255, None),
    ],
)
def test_only_a_system_cases_file_is_refused_as_one(fresh, name, why):
    m = json.loads((fresh / "manifest.json").read_text())
    if len(name) <= 255:  # the file system's own limit
        (fresh / name).write_bytes(b"x")
    m["files"][name] = hashlib.sha256(b"x").hexdigest()
    (fresh / "manifest.json").write_text(json.dumps(m))
    if why is None:
        assert name in read_manifest(fresh)["files"]
        return
    with pytest.raises(ContractError, match=why):
        read_manifest(fresh)


@pytest.mark.parametrize(
    ("key", "value"),
    [("pack_version", "2"), ("pack_version", None), ("pack", "psse_v35")],
)
def test_an_unknown_pack_or_version_is_refused(fresh, key, value):
    m = json.loads((fresh / "manifest.json").read_text())
    m[key] = value
    (fresh / "manifest.json").write_text(json.dumps(m))
    with pytest.raises(ContractError, match="is not one this reader knows"):
        judge_pack(fresh, PROFILE, RATINGS)


# --- ratings (K6) --------------------------------------------------------------------


def test_a_rated_pack_binds_its_ratings_and_is_judged_on_them(tmp_path):
    own = PackRatings(100.0, 50.0, "plant nameplate", CAMPUS_HASH)
    _hc, m, out = _write(tmp_path, plant=PLANT, ratings=own)
    assert m["files"]["ratings.json"] == RB._sha256(out / "ratings.json")
    assert {k: m[k] for k in own.as_dict()} == own.as_dict()
    assert m["data_hash"] == RB._files_hash(m["files"])
    _results(out, _battery(out))
    j = judge_pack(out, PROFILE)  # no caller ratings: the pack's own
    assert j["header"]["rating_source"] == "plant nameplate"
    assert j["header"]["campus_data_hash"] == CAMPUS_HASH
    by = {c["case_id"]: c["status"] for c in j["cases"]}
    assert [by[i] for i in (PASS_ID, TRIP_ID, POLL_ID)] == ["pass", "fail", "unknown"]
    # the ratings file is bound: one byte changed is refused by name
    _flip_one_byte(out / "ratings.json")
    with pytest.raises(ContractError, match="ratings.json's SHA-256"):
        judge_pack(out, PROFILE)


def test_a_rated_pack_refuses_ratings_the_manifest_does_not_hold(tmp_path):
    own = PackRatings(100.0, 50.0, "plant nameplate", CAMPUS_HASH)
    _hc, _m, out = _write(tmp_path, plant=PLANT, ratings=own)
    m = json.loads((out / "manifest.json").read_text())
    m["rated_mw"] = 120.0
    (out / "manifest.json").write_text(json.dumps(m))
    with pytest.raises(ContractError, match="ratings differ"):
        judge_pack(out, PROFILE)


def test_an_unrated_pack_without_caller_ratings_never_passes_a_loading_check(judged):
    _m, out, _j = judged
    j = judge_pack(out, PROFILE)  # neither the pack nor the caller rates the plant
    case = next(c for c in j["cases"] if c["case_id"] == PASS_ID)
    rows = _rows(case)
    # the P-based row is not evaluated (unknown, never pass), so neither is the case
    assert rows["active_power_recovery"]["status"] == "unknown"
    assert (
        rows["active_power_recovery"]["detail"]
        == "the case maps no channel to role 'p'"
    )
    assert case["status"] == "unknown"
    # and the header names the missing rating
    assert j["header"]["rated_p_base"] == "no rated P"
    assert j["header"]["ratings"]["rated_mw"] is None
    assert "rating_source" not in j["header"]


@pytest.mark.parametrize("sha", [None, 123, ["0" * 64]])
def test_a_files_entry_that_is_not_name_sha256_is_refused(fresh, sha):
    m = json.loads((fresh / "manifest.json").read_text())
    m["files"]["README.md"] = sha
    (fresh / "manifest.json").write_text(json.dumps(m))
    with pytest.raises(ContractError, match="is not name: sha256"):
        judge_pack(fresh, PROFILE, RATINGS)


def test_the_data_hash_recipe_is_in_name_order_and_pinned():
    import hashlib

    from gridspine.handoff.test_battery import files_hash

    a, b = "a" * 64, "b" * 64
    text = f"a.txt:{a}\nb.txt:{b}\n"
    want = hashlib.sha256(text.encode()).hexdigest()
    assert (
        files_hash({"b.txt": b, "a.txt": a})
        == files_hash({"a.txt": a, "b.txt": b})
        == want
    )


def test_a_listed_symlink_out_of_the_pack_is_refused(fresh, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("x")
    (fresh / "README.md").unlink()
    (fresh / "README.md").symlink_to(outside)
    m = json.loads((fresh / "manifest.json").read_text())
    m["files"]["README.md"] = RB._sha256(outside)
    (fresh / "manifest.json").write_text(json.dumps(m))
    with pytest.raises(ContractError, match="'README.md', which is not a file inside"):
        judge_pack(fresh, PROFILE, RATINGS)


# --- a pack without a governor ----------------------------------------------------------


def _incomplete(out, tmp_path):
    copy = tmp_path / "pack"
    shutil.copytree(out, copy)
    m = json.loads((copy / "manifest.json").read_text())
    m["incomplete"] = {"no_governor": ["GEN1"], "why": "This pack is incomplete."}
    (copy / "manifest.json").write_text(json.dumps(m))
    return copy


def test_results_of_an_incomplete_pack_do_not_pass_on_active_power(judged, tmp_path):
    _m, out, complete = judged
    j = judge_pack(_incomplete(out, tmp_path), PROFILE, RATINGS)
    before, after = (
        {c["case_id"]: c for c in x["cases"]}[PASS_ID] for x in (complete, j)
    )
    assert (before["status"], after["status"]) == ("pass", "unknown")
    assert after["detail"] == "Not judged: no governor for “GEN1”."
    changed = {k for k, r in _rows(after).items() if r != _rows(before)[k]}
    assert changed == {
        k
        for k, r in _rows(before).items()
        if k in ("active_power_recovery", "active_power_ramp") and r["status"] == "pass"
    }
    assert "active_power_recovery" in changed
    for k in changed:
        assert _rows(after)[k]["status"] == "unknown"
        assert _rows(after)[k]["detail"].endswith("Not judged: no governor for “GEN1”.")
    assert {c["case_id"]: c["status"] for c in j["cases"]}[TRIP_ID] == "fail"


@pytest.mark.parametrize(
    "kind, check",
    [
        ("fault_3ph", "active_power_recovery"),
        ("fault_3ph", "active_power_ramp"),
        ("fault_1ph", "active_power_recovery"),
        ("fault_1ph", "active_power_ramp"),
        ("p_step", "rise_time"),
        ("p_step", "settling_time"),
        ("p_step", "overshoot"),
        ("f_step", "droop"),
    ],
)
def test_each_check_on_active_power_is_no_pass_without_a_governor(kind, check):
    def row(name, status, detail=""):
        return {"check": name, "status": status, "detail": detail}

    case = {
        "kind": kind,
        "detail": "",
        "rows": [
            row(check, "pass", "base"),
            row(check, "fail"),
            row("stays_connected", "pass"),
        ],
    }
    RB._no_power_pass(case, "why")
    assert case["detail"] == ""  # it fails, so "not judged" is not what to say of it
    assert case["rows"] == [
        row(check, "unknown", "base; why"),
        row(check, "fail"),
        row("stays_connected", "pass"),
    ]
    case["rows"] = [row(check, "pass")]
    RB._no_power_pass(case, "why")
    assert case["detail"] == "why"


def test_the_reason_names_up_to_five_gensets_and_what_they_lack():
    say = RB._lacks
    assert say({"no_governor": ["A"], "no_dynamics": ["B", "C"]}) == (
        "Not judged: no governor for “A”, no dynamic model for “B” and “C”."
    )
    assert say({"no_governor": list("ABCDEFG")}) == (
        "Not judged: no governor for “A”, “B”, “C”, “D”, “E” and 2 more."
    )
    assert say({"why": "x"}) == "Not judged: the case is incomplete."


def test_a_voltage_step_does_not_rest_on_the_governor():
    case = {
        "kind": "v_step",
        "detail": "",
        "rows": [{"check": "rise_time", "status": "pass", "detail": ""}],
    }
    RB._no_power_pass(case, "why")
    assert case["rows"][0]["status"] == "pass" and case["detail"] == ""
