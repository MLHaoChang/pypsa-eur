# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""DC 05d: a scorecard note reads as separate sentences, each ending in a full stop."""

import pytest

from services.adequacy.grid_readiness import _note_sentences as S


@pytest.mark.parametrize(
    "note, want",
    [
        ("", ""),
        ("one clause", "One clause."),
        ("a; b", "A. B."),
        ("already done.", "Already done."),
        ("is it?; yes!", "Is it? Yes!"),
        ("lists as: ", "Lists as."),
        ("x (a; b); c", "X (a; b). C."),
        ("x [a; b]; c", "X [a; b]. C."),
        ("a ); b", "A ). B."),
        ("no input: Motor rating not set", "No input: Motor rating not set."),
        ("p_nom low; S_k 5 MVA", "p_nom low. S_k 5 MVA."),
        ("a;b", "A. B."),
        ("eGrid offline; b", "eGrid offline. B."),
        ("no unit named “a; b”; c", "No unit named “a; b”. C."),
        ("compressor: rated 2 MW", "compressor: rated 2 MW."),
        ("a; ; b", "A. B."),
    ],
)
def test_note_sentences(note, want):
    assert S(note) == want


@pytest.mark.parametrize(
    "note, keep, want",
    [
        ("Your assumption: a; b; c", ["a; b; c"], "Your assumption: a; b; c."),
        ("x; typed note; y", ["typed note"], "X. typed note. Y."),
    ],
)
def test_user_typed_text_stays_as_written(note, keep, want):
    assert S(note, keep) == want


def _every_sentence_clean(text):
    import re

    depth, bare = 0, ""
    for ch in text:
        depth = max(0, depth + (ch in "([“") - (ch in ")]”"))
        bare += "" if depth else ch
    assert text.endswith(".") or text.endswith("?") or text.endswith("!"), text
    assert "; " not in bare and ";" not in bare, text
    assert not re.search(r"\. [a-z]+(?=[ .,;)])", text), text


def _workload_projects():
    from tests import test_grid_readiness as TG

    kinds = [
        ("eh_datacenter", {"utilisation": k})
        for k in ("ai_training", "inference", "flat", "mixed")
    ]
    others = [(t, None) for t in TG.T.BUILDERS if t != "eh_datacenter"]
    return kinds + others


@pytest.mark.parametrize("tid, load", _workload_projects(), ids=lambda v: str(v))
def test_every_scorecard_note_reads_as_sentences(tmp_path, tid, load):
    from tests import test_grid_readiness as TG

    d, n = TG._project(tmp_path, tid, dc_load=load)
    for row in TG.G.grid_readiness(d, n, TG.PROFILE)["rows"]:
        if row["note"]:
            _every_sentence_clean(row["note"])
        after = row.get("after_battery")
        if after and after.get("note"):
            _every_sentence_clean(after["note"])


def test_a_unit_named_like_a_word_does_not_quote_the_fixed_wording():
    from services.adequacy.grid_readiness import _after_note

    text = (
        "2030: of the 3 MW step, batteries hold 0 MW to the 3 MW/min limit; the UPS walks 3 MW in over 15 s; "
        "short by the smoothing screen: 'UPS' walks in over 15 s (UPS, assumed); UPS, limit sized by the run, not counted"
    )
    got = _after_note(text, ["UPS"], ["limit"])
    assert (
        "to the 3 MW/min limit." in got
        and "The UPS walks" in got
        and "smoothing screen:" in got
    )
    assert "“UPS” walks in over 15 s (UPS, assumed)" in got
    assert got.endswith("“UPS”, “Limit” sized by the run, not counted.")
