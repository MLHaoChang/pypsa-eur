"""DC 50 PR-2: the EMT pack's load playback (gridspine.handoff.emt_playback)."""

import csv
import dataclasses
import hashlib
import io
import json

import numpy as np
import pandas as pd
import pytest

from gridspine.handoff import emt_playback as PLAY
from gridspine.handoff.emt_pack import bundle_emt_pack
from gridspine.handoff.emt_playback import MAX_SAMPLES, Playback, PlaybackWindow
from gridspine.ingest.campus import build_campus
from gridspine.readback.pack import read_manifest
from gridspine.schema.contracts import ContractError
from tests.gridspine.test_campus_series_capacitors import cap_spec
from tests.gridspine.test_emt_pack import pack

D6, D7 = "6" * 64, "7" * 64
WHY = "no smoothing run of the load-side battery is stored"


def smoothed(i=0, **kw):
    """Four 0.5 s samples; the battery discharges 2 MW at the second (12 = 10 + 2)."""
    base = {
        "index": i,
        "snapshot": "2028-01-01T05:00:00",
        "event": "peak hour",
        "resolution_s": 0.5,
        "focus_s": (0.5, 1.5),
        "load_mw": ("10.000000", "12.000000", "9.000000", "10.000000"),
        "poc_mw": ("10.000000", "10.000000", "10.000000", "10.000000"),
        "bess_mw": ("0.000000", "2.000000", "-1.000000", "0.000000"),
    }
    return PlaybackWindow(**{**base, **kw})


def unsmoothed(i=0, **kw):
    return smoothed(i, **{"poc_mw": None, "bess_mw": None, "source_reason": WHY, **kw})


def long_window(n, res=0.02, focus=(100.0, 100.1), i=0):
    """``n`` samples of a load that is its own sample number, but for one 500 MW spike."""
    load = np.arange(n, dtype=float)
    load[5001] += 500.0
    return unsmoothed(
        i,
        resolution_s=res,
        focus_s=focus,
        load_mw=tuple(repr(float(v)) for v in load),
    ), load


def loads(*rows):
    return pd.DataFrame(rows, columns=["kind", "name", "in_service", "p_mw [MW]"])


ONE = loads(("load", "DC", 1, 40.0), ("sgen", "PV", 1, 7.0))


def table(text):
    return list(csv.DictReader(io.StringIO(text)))


# --- the window files ----------------------------------------------------------


def test_a_smoothed_window_is_written_sample_for_sample_in_the_callers_text():
    texts, gaps = PLAY.playback_texts(Playback((smoothed(),), D6, D7), ONE)
    assert set(texts) == {"playback/window-0.csv", "playback/windows.csv"}
    assert texts["playback/window-0.csv"] == (
        "time_s [s],load_mw [MW],poc_mw [MW],bess_mw [MW]\n"
        "0.000000,10.000000,10.000000,0.000000\n"
        "0.500000,12.000000,10.000000,2.000000\n"
        "1.000000,9.000000,10.000000,-1.000000\n"
        "1.500000,10.000000,10.000000,0.000000\n"
    )
    assert gaps == []


def test_battery_power_is_positive_when_it_discharges():
    texts, _ = PLAY.playback_texts(Playback((smoothed(),), D6, D7), ONE)
    r = table(texts["playback/window-0.csv"])[1]
    load, poc, bess = (float(r[f"{c}_mw [MW]"]) for c in ("load", "poc", "bess"))
    assert (load, poc, bess) == (12.0, 10.0, 2.0) and load == poc + bess
    assert "positive when it discharges:\nload = POC + battery" in PLAY.README_NOTE


def test_an_unsmoothed_window_leaves_poc_and_battery_empty_and_lists_why():
    pb = Playback((smoothed(0), unsmoothed(1)), D6, D7)
    texts, gaps = PLAY.playback_texts(pb, ONE)
    assert texts["playback/window-1.csv"].splitlines()[2] == "0.500000,12.000000,,"
    assert gaps == [
        {
            "sheet": "playback",
            "element": "window-1",
            "param": "poc_mw, bess_mw",
            "why": WHY,
        }
    ]
    a, b = table(texts["playback/windows.csv"])
    assert (a["source"], a["source_reason"], a["smoothing_digest"]) == (
        "smoothed",
        "",
        D7,
    )
    assert (b["source"], b["source_reason"], b["smoothing_digest"]) == (
        "unsmoothed",
        WHY,
        "",
    )
    assert a["hires_digest"] == b["hires_digest"] == D6
    assert (b["max_step_poc_mw [MW]"], b["max_step_bess_mw [MW]"]) == ("", "")


def test_the_index_row_of_a_window_by_hand():
    """Load steps 2, 3, 1 -> 3; POC 0; battery 2, 3, 1 -> 3; mean (10+12+9+10)/4 = 10.25."""
    texts, _ = PLAY.playback_texts(Playback((smoothed(),), D6, D7), ONE)
    (r,) = table(texts["playback/windows.csv"])
    assert r == {
        "window": "0",
        "file": "playback/window-0.csv",
        "focus_file": "",
        "source": "smoothed",
        "source_reason": "",
        "smoothing_digest": D7,
        "hires_digest": D6,
        "snapshot": "2028-01-01T05:00:00",
        "event": "peak hour",
        "load_elements": "DC",
        "resolution_s [s]": "0.5",
        "samples [-]": "4",
        "source_resolution_s [s]": "0.5",
        "source_samples [-]": "4",
        "block_samples [-]": "1",
        "max_step_load_mw [MW]": "3.0",
        "max_step_poc_mw [MW]": "0.0",
        "max_step_bess_mw [MW]": "3.0",
        "focus_start_s [s]": "0.5",
        "focus_end_s [s]": "1.5",
        "focus_file_start_s [s]": "",
        "focus_file_end_s [s]": "",
        "focus_file_samples [-]": "",
        "window_mean_load_mw [MW]": "10.25",
        "dispatch_load_mw [MW]": "40.0",
    }


# --- averaging -----------------------------------------------------------------


@pytest.mark.parametrize(
    "n, block",
    [(MAX_SAMPLES, 1), (MAX_SAMPLES + 1, 7), (2 * MAX_SAMPLES, 2), (180_000, 5)],
)
def test_the_block_is_the_smallest_divisor_that_fits(n, block):
    """36001 = 7 x 37 x 139."""
    assert long_window(n)[0].block == block


def test_a_window_that_needs_too_long_a_block_is_refused():
    n = next(
        n for n in range(MAX_SAMPLES + 1, 40_000) if all(n % k for k in range(2, 101))
    )
    with pytest.raises(
        ContractError, match=rf"window 0: samples: {n} samples cannot be averaged"
    ):
        long_window(n)


def test_an_averaged_window_keeps_the_energy_and_records_the_step_it_hides():
    """
    72,000 samples in blocks of 2: means 0.5, 2.5, ...; the spike at 5001 gives 5000.5 + 250.

    The largest original step is 501 MW (5000 -> 5501); after averaging it would read 252.
    """
    w, load = long_window(2 * MAX_SAMPLES)
    texts, _ = PLAY.playback_texts(Playback((w,), D6), ONE)
    rows = table(texts["playback/window-0.csv"])
    got = [float(r["load_mw [MW]"]) for r in rows]
    assert len(rows) == MAX_SAMPLES
    assert got[:2] == [0.5, 2.5] and got[2500] == 5250.5
    assert [r["time_s [s]"] for r in rows[:3]] == ["0.000000", "0.040000", "0.080000"]
    assert np.sum(got) * 2 == pytest.approx(load.sum(), rel=1e-12)
    (r,) = table(texts["playback/windows.csv"])
    assert r["max_step_load_mw [MW]"] == "501.0"
    assert (r["block_samples [-]"], r["samples [-]"], r["source_samples [-]"]) == (
        "2",
        "36000",
        "72000",
    )
    assert (r["resolution_s [s]"], r["source_resolution_s [s]"]) == ("0.04", "0.02")
    assert (
        rows[0]["poc_mw [MW]"] == rows[0]["bess_mw [MW]"] == ""
        and r["max_step_bess_mw [MW]"] == ""
    )


def test_averaging_keeps_the_poc_and_battery_steps_apart():
    """W1: each series its own mean, its own hidden step and its own original samples in the focus file."""
    n = 2 * MAX_SAMPLES
    bess, poc = np.zeros(n), np.full(n, 10.0)
    bess[5001], poc[5003] = 4.0, 7.0
    cells = {"poc_mw": poc, "bess_mw": bess, "load_mw": poc + bess}
    w = smoothed(
        resolution_s=0.02,
        focus_s=(100.0, 100.1),
        **{k: tuple(repr(float(x)) for x in v) for k, v in cells.items()},
    )
    texts, _ = PLAY.playback_texts(Playback((w,), D6, D7), ONE)
    rows = table(texts["playback/window-0.csv"])
    names = ("load_mw [MW]", "poc_mw [MW]", "bess_mw [MW]")
    assert [rows[2500][k] for k in names] == ["12.0", "10.0", "2.0"]
    assert [rows[2501][k] for k in names] == ["8.5", "8.5", "0.0"]
    focus = table(texts["playback/window-0-focus.csv"])
    assert [[r[k] for k in names] for r in focus[1:4]] == [
        ["14.0", "10.0", "4.0"],
        ["10.0", "10.0", "0.0"],
        ["7.0", "7.0", "0.0"],
    ]
    (r,) = table(texts["playback/windows.csv"])
    steps = [r[f"max_step_{k}_mw [MW]"] for k in ("load", "poc", "bess")]
    assert steps == ["4.0", "3.0", "4.0"]


def test_an_averaged_window_writes_the_original_samples_of_its_event():
    """Focus 100.0-100.1 s at 0.02 s: samples 5000 to 5004, the spike at 5001 among them."""
    w, _ = long_window(2 * MAX_SAMPLES)
    texts, _ = PLAY.playback_texts(Playback((w,), D6), ONE)
    assert (
        texts["playback/window-0-focus.csv"].splitlines()[0]
        == texts["playback/window-0.csv"].splitlines()[0]
    )
    assert texts["playback/window-0-focus.csv"].splitlines()[1:] == [
        "100.000000,5000.0,,",
        "100.020000,5501.0,,",
        "100.040000,5002.0,,",
        "100.060000,5003.0,,",
        "100.080000,5004.0,,",
    ]
    (r,) = table(texts["playback/windows.csv"])
    assert r["focus_file"] == "playback/window-0-focus.csv"
    assert (
        float(r["focus_file_start_s [s]"]),
        float(r["focus_file_end_s [s]"]),
    ) == pytest.approx((100.0, 100.1))
    assert r["focus_file_samples [-]"] == "5"


def test_a_long_focus_is_cut_to_the_file_limit_about_its_middle():
    """Focus 0-1000 s at 0.02 s is samples 0-50000: 36,000 about the middle are 7000-43000."""
    w, _ = long_window(180_000, focus=(0.0, 1000.0))
    assert w.focus_range == (7000, 43_000)
    assert len(w.texts["playback/window-0-focus.csv"].splitlines()) == MAX_SAMPLES + 1


@pytest.mark.parametrize(
    "focus, samples",
    [((100.0, 100.001), (5000, 5001)), ((1439.999, 1440.0), (71_999, 72_000))],
)
def test_a_focus_shorter_than_a_sample_still_writes_one(focus, samples):
    """An event inside one 0.02 s sample, in the middle and at the very end of the window."""
    w, _ = long_window(2 * MAX_SAMPLES, focus=focus)
    first, end = w.focus_range
    assert (first, end) == samples


def test_the_time_column_does_not_drift():
    w, _ = long_window(MAX_SAMPLES, res=0.1, focus=(0.0, 1.0))
    assert w.texts["playback/window-0.csv"].splitlines()[-1].startswith("3599.900000,")


# --- the load elements ---------------------------------------------------------


def test_several_load_elements_are_named_summed_and_their_split_listed():
    inj = loads(
        ("load", "A", 1, 30.0),
        ("load", "B", 1, 12.5),
        ("load", "OFF", 0, 99.0),
        ("sgen", "PV", 1, 7.0),
    )
    texts, gaps = PLAY.playback_texts(Playback((smoothed(),), D6, D7), inj)
    (r,) = table(texts["playback/windows.csv"])
    assert (r["load_elements"], r["dispatch_load_mw [MW]"]) == ("A; B", "42.5")
    assert gaps == [
        {
            "sheet": "playback",
            "element": "A; B",
            "param": "load_split",
            "why": PLAY.SPLIT_WHY,
        }
    ]


def test_no_load_in_service_is_listed_and_its_total_left_empty():
    texts, gaps = PLAY.playback_texts(
        Playback((smoothed(),), D6, D7), loads(("load", "A", 0, 30.0))
    )
    (r,) = table(texts["playback/windows.csv"])
    assert (r["load_elements"], r["dispatch_load_mw [MW]"]) == ("", "")
    assert [(g["element"], g["param"], g["why"]) for g in gaps] == [
        ("load playback", "load_element", PLAY.NO_LOAD_WHY)
    ]


# --- refusals ------------------------------------------------------------------


@pytest.mark.parametrize(
    "kw, field",
    [
        ({"index": -1}, "index"),
        ({"index": True}, "index"),
        ({"index": 1.5}, "index"),
        ({"index": "0"}, "index"),
        ({"snapshot": ""}, "snapshot"),
        ({"snapshot": 5}, "snapshot"),
        ({"event": None}, "event"),
        ({"resolution_s": 0.0}, "resolution_s"),
        ({"resolution_s": float("nan")}, "resolution_s"),
        ({"resolution_s": True}, "resolution_s"),
        ({"resolution_s": float("inf")}, "resolution_s"),
        ({"resolution_s": "1"}, "resolution_s"),
        ({"bess_mw": None}, "poc_mw, bess_mw"),
        ({"source_reason": "x"}, "source_reason"),
        ({"load_mw": ()}, "load_mw"),
        ({"load_mw": None}, "load_mw"),
        ({"load_mw": ("1.0", "nan", "1.0", "1.0")}, "load_mw"),
        ({"load_mw": ("1.0", "1e999", "1.0", "1.0")}, "load_mw"),
        ({"load_mw": ("1.0", "1_0", "1.0", "1.0")}, "load_mw"),
        ({"load_mw": (1.0, 2.0, 3.0, 4.0)}, "load_mw"),
        ({"poc_mw": ("1.0",)}, "poc_mw"),
        ({"bess_mw": ("1.0", "", "1.0", "1.0")}, "bess_mw"),
        ({"focus_s": (1.0, 1.0)}, "focus_s"),
        ({"focus_s": (-0.5, 1.0)}, "focus_s"),
        ({"focus_s": (0.0, 2.5)}, "focus_s"),
        ({"focus_s": (0.0,)}, "focus_s"),
        ({"focus_s": (False, 1.0)}, "focus_s"),
        ({"focus_s": (0.0, 1.0, 1.5)}, "focus_s"),
        ({"focus_s": {0.5: 1, 1.5: 1}}, "focus_s"),
        ({"focus_s": (0.0, float("inf"))}, "focus_s"),
    ],
)
def test_a_malformed_window_is_refused_by_field(kw, field):
    with pytest.raises(ContractError, match=rf"^EMT playback: window .+: {field}: "):
        smoothed(**kw)


@pytest.mark.parametrize(
    "kw, says",
    [
        ({"poc_mw": ("1.0",)}, "poc_mw: holds 1 samples, the load 4"),
        ({"load_mw": None}, "load_mw: holds 0 samples, the load 0"),
    ],
)
def test_a_series_of_another_length_is_refused_with_both_counts(kw, says):
    with pytest.raises(ContractError, match=says):
        smoothed(**kw)


def test_an_unsmoothed_window_needs_its_reason():
    with pytest.raises(ContractError, match="source_reason"):
        unsmoothed(source_reason="")


@pytest.mark.parametrize(
    "kw, what",
    [
        ({}, "either windows or the reason"),
        (
            {"windows": (smoothed(),), "hires_digest": D6, "smoothing_digest": D7, "reason": "x"},
            "either windows or the reason",
        ),
        ({"windows": (smoothed(1),), "hires_digest": D6, "smoothing_digest": D7}, "numbered"),
        ({"windows": (smoothed(),), "hires_digest": "6", "smoothing_digest": D7}, "hires_digest"),
        ({"windows": (smoothed(),), "hires_digest": D6}, "smoothing_digest"),
        ({"windows": (unsmoothed(),), "hires_digest": D6, "smoothing_digest": D7}, "smoothing_digest"),
        ({"reason": "x", "hires_digest": D6}, "hires_digest"),
    ],
)  # fmt: skip
def test_a_malformed_playback_is_refused(kw, what):
    with pytest.raises(ContractError, match=what):
        Playback(**kw)


# --- in the pack ---------------------------------------------------------------


def files(root):
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in root.rglob("*")
        if p.is_file()
    }


def bundled(tmp_path, playback):
    camp = build_campus(cap_spec())
    rows = pd.DataFrame({"unit_id": [], "p_mw": [], "status": []})
    bundle_emt_pack(tmp_path, camp, rows, playback=playback)
    return tmp_path / "emt"


def test_the_playback_adds_only_its_files_its_note_and_its_rows(tmp_path):
    plain = files(bundled(tmp_path / "a", None))
    full = files(bundled(tmp_path / "b", Playback((smoothed(), unsmoothed(1)), D6, D7)))
    assert set(full) - set(plain) == {
        "playback/windows.csv",
        "playback/window-0.csv",
        "playback/window-1.csv",
    }
    changed = {f for f in plain if full[f] != plain[f]}
    assert changed == {"README.md", "to_be_supplied.csv", "manifest.json"}
    assert full["README.md"].decode() == plain["README.md"].decode() + PLAY.README_NOTE
    before, after = (x["to_be_supplied.csv"].decode() for x in (plain, full))
    assert after.startswith(before)
    assert after[len(before) :] == f'playback,window-1,"poc_mw, bess_mw",{WHY}\n'
    a, b = (json.loads(x["manifest.json"]) for x in (plain, full))
    assert set(a) == set(b)
    assert {k for k in a if a[k] != b[k]} == {"files", "data_hash"}


def test_a_playback_without_a_window_adds_one_row_and_no_file(tmp_path):
    plain = files(bundled(tmp_path / "a", None))
    full = files(bundled(tmp_path / "b", Playback(reason="not generated")))
    assert set(full) == set(plain)
    assert full["README.md"] == plain["README.md"]
    added = full["to_be_supplied.csv"][len(plain["to_be_supplied.csv"]) :].decode()
    assert added == 'playback,load playback,"load_mw, poc_mw, bess_mw",not generated\n'


def test_the_dispatch_load_is_the_networks_own(tmp_path):
    emt = bundled(tmp_path, Playback((smoothed(),), D6, D7))
    inj = pd.read_csv(emt / "network" / "injections.csv")
    live = inj[(inj["kind"] == "load") & (inj["in_service"] == 1)]
    r = pd.read_csv(emt / "playback" / "windows.csv").iloc[0]
    assert len(live) and r["load_elements"] == "; ".join(live["name"])
    assert r["dispatch_load_mw [MW]"] == pytest.approx(live["p_mw [MW]"].sum())


def test_the_standalone_writer_takes_a_playback_too(tmp_path):
    p = pack(tmp_path, playback=Playback((smoothed(),), D6, D7))
    f = p.path / "playback" / "window-0.csv"
    assert (
        p.manifest["files"]["playback/window-0.csv"]
        == hashlib.sha256(f.read_bytes()).hexdigest()
    )


@pytest.mark.parametrize("name", ["playback/window-0.csv", "playback/windows.csv"])
@pytest.mark.parametrize("edit", ["edited", "missing"])
def test_the_read_back_refuses_an_edited_or_missing_playback_file(tmp_path, name, edit):
    emt = pack(tmp_path, network=True, playback=Playback((smoothed(),), D6, D7)).path
    read_manifest(emt)
    if edit == "edited":
        (emt / name).write_text((emt / name).read_text().replace("12.0", "13.0") + "\n")
    else:
        (emt / name).unlink()
    with pytest.raises(ContractError, match=name):
        read_manifest(emt)


def test_the_playback_holds_no_state_between_hours():
    pb = Playback((smoothed(),), D6, D7)
    first, _ = PLAY.playback_texts(pb, ONE)
    other, _ = PLAY.playback_texts(pb, loads(("load", "DC", 1, 5.0)))
    again, _ = PLAY.playback_texts(pb, ONE)
    assert first == again and first != other
    assert dataclasses.replace(pb) == pb
