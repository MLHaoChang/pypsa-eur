# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Who reads the source words of a campus file, and that no new word makes a value read stronger than it is (E7-07)."""

import copy
from types import SimpleNamespace

import pandas as pd
import pytest

from gridspine.drivers import campus_study as cs
from gridspine.handoff import campus_bundle as cb
from gridspine.ingest.campus import build_campus
from gridspine.producers.campus import draft_campus
from gridspine.schema.contracts import ContractError
from gridspine.schema.sources import SOURCES, WRITTEN_BY_DRAFT, is_assumed
from gridspine.static import campus_reactive, island_hours
from gridspine.static.campus_load_pf import UNITY, with_load_pf
from gridspine.static.subsync_scan import SERIES
from tests.gridspine.test_campus_from_pypsa import hub

WORDS = [
    *((w, True) for w in ("assumed", "calculated", "a word of tomorrow", "", None, float("nan"))),
    *((w, False) for w in ("measured", "datasheet", "result", "project", "user")),
]


@pytest.mark.parametrize(("word", "assumed"), WORDS)
def test_only_the_known_words_are_not_assumed(word, assumed):
    assert is_assumed(word) is assumed


def test_a_draft_writes_none_of_the_users_words():
    assert SOURCES - WRITTEN_BY_DRAFT == {"measured", "datasheet", "user"}


def _campus(word):
    params = pd.DataFrame(
        [("PV1", "s_mva", 10.0, word), ("PV1", "k_sc", 1.2, word)],
        columns=["element", "param", "value", "source"],
    )
    units = pd.DataFrame({"kind": ["pv"], "p_mw": [9.5], "s_mva": [10.0]}, index=["PV1"])
    return SimpleNamespace(params=params, units=units)


@pytest.mark.parametrize(("word", "assumed"), WORDS)
def test_the_lists_of_assumed_inputs_follow_the_one_rule(word, assumed):
    c = _campus(word)
    assert island_hours._assumed_params(c, ["PV1"]) == ({"PV1.s_mva", "PV1.k_sc"} if assumed else set())
    said = campus_reactive.supplier_rating(c)
    assert said == f"rated power factor 0.95, {'assumed' if assumed else word}"


@pytest.mark.parametrize("word", sorted(SOURCES))
def test_the_exports_take_a_value_worked_out_from_an_assumed_one_for_a_placeholder(word):
    source = cb._source(_campus(word), "PV1", "s_mva")
    assert source == f"campus ({word})"
    assert cb._placeholder(source) is is_assumed(word)


@pytest.mark.parametrize("word", ["result", "project", "calculated", "user"])
def test_the_strength_study_never_reads_a_new_word_as_a_datasheet(word):
    assert cs._gc03_source(_campus(word), "PV1", "k_sc") == "assumed"


@pytest.mark.parametrize("word", ["result", "project", "calculated", "user"])
def test_a_clear_on_torsional_modes_waits_on_them_as_before(word):
    """A clear screen rests on assumed modes only when they count as assumed."""
    row = {"kind": SERIES, "machine": "G", "mode_hz": 20.0, "verdict": "clear",
           "assumed": False, "note": "", "margin_hz": 5.0}
    campus = SimpleNamespace(
        torsional_modes={"G": [20.0]}, torsional_mode_sources={"G": [word]},
        units=pd.DataFrame({"kind": ["genset"]}, index=["G"]),
    )
    out = cs._mode_coverage(campus, pd.DataFrame([row]))
    assert out.at[0, "mode_source"] == word
    assert bool(out.at[0, "assumed"]) is is_assumed(word)


def test_every_word_is_accepted_on_every_value_and_an_unknown_one_is_refused():
    spec = draft_campus(hub()).spec
    want = build_campus(spec).net
    for word in SOURCES:
        s = _marked(spec, word)
        assert build_campus(s).net.bus.equals(want.bus) and build_campus(s).net.trafo.equals(want.trafo)
    with pytest.raises(ContractError, match="unknown source"):
        build_campus(_marked(spec, "guessed"))


@pytest.mark.parametrize("word", sorted(SOURCES))
def test_the_other_load_power_factors_are_tried_for_an_assumed_one_only(word):
    s = {"campus": {"units": {"L": {"kind": "load", "pypsa_name": "l", "pf": {"value": 0.95, "source": word}}}}}
    assert bool(with_load_pf(s, UNITY)[1]) is is_assumed(word)


def _marked(spec, word):
    def walk(x):
        if isinstance(x, dict):
            return {**x, "source": word} if set(x) == {"value", "source"} else {k: walk(v) for k, v in x.items()}
        return x

    return walk(copy.deepcopy(spec))
