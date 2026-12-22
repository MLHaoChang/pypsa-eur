"""The one list of sources of an engine input (SOURCE-FLAG-1, `.scratch/value-sources/spec.md` (b))."""

import pytest

from services import value_sources as vs
from services.study_chain import record as R

DOC = {"text": "Vendor sheet 7"}


def test_the_list_extends_the_study_chains_and_keeps_its_ids():
    assert R.PROVENANCES[:5] == ("library", "user", "imported", "measured", "assumed")
    assert set(vs.WORDS) == set(R.PROVENANCES)
    assert set(R.PROVENANCES[5:]) == {"result", "code", "calculated", "research"}


def test_strength_order_of_gk_gridspine():
    order = [
        vs.Source("measured"),
        vs.Source("library", word="Datasheet", reference=DOC),
        vs.Source("code"),
        vs.Source("user", reference=DOC),
        vs.Source("imported"),
        vs.Source("library"),
        vs.Source("research"),
        vs.Source("assumed"),
        vs.UNRECORDED,
    ]
    ranks = [vs.strength(s) for s in order]
    assert ranks == sorted(ranks, reverse=True) and len(set(ranks)) == len(ranks)
    assert vs.weakest(order) is vs.UNRECORDED
    assert vs.strength(vs.Source("imported", reference=DOC)) == vs.strength(
        vs.Source("user", reference=DOC)
    )


@pytest.mark.parametrize(
    "source, assumed, text",
    [
        (vs.Source("measured"), False, "Measured"),
        (vs.Source("user"), False, "Entered by hand"),
        (vs.Source("imported"), False, "From a file"),
        (
            vs.Source("code", reference={"text": "DCC", "clause": "Art. 15(1)(a)"}),
            False,
            "Grid code, DCC, Art. 15(1)(a)",
        ),
        (vs.Source("library"), True, "Library"),
        (vs.Source("library", kept=True), False, "Library · confirmed"),
        (
            vs.Source("library", word="Datasheet", reference=DOC),
            False,
            "Datasheet, Vendor sheet 7",
        ),
        (vs.Source("research", word="Industry figure"), True, "Industry figure"),
        (vs.Source("assumed"), True, "Default, no source"),
        (vs.UNRECORDED, True, "Source not recorded"),
        (vs.Source("code", unconfirmed=True), True, "Grid code"),
    ],
)
def test_what_is_assumed_and_what_the_reader_sees(source, assumed, text):
    assert (vs.is_assumed(source), vs.text(source)) == (assumed, text)


def test_a_kept_limit_that_is_not_confirmed_stays_assumed():
    assert vs.is_assumed(vs.Source("code", unconfirmed=True, kept=True))


def test_a_calculated_value_is_assumed_when_any_input_is_and_names_it():
    peak = vs.Input("peak load", vs.Source("result", word="Dispatch"))
    pf = vs.Input("power factor", vs.Source("assumed"), "0.98")
    got = vs.calculated([peak, pf])
    assert vs.is_assumed(got)
    assert (
        vs.text(got) == "Calculated from peak load and an assumed power factor of 0.98"
    )
    entered = vs.calculated([peak, vs.Input("power factor", vs.Source("user"), "0.95")])
    assert not vs.is_assumed(entered)
    assert vs.text(entered) == "Calculated from peak load and power factor 0.95"


def test_assumed_passes_through_two_calculations():
    inner = vs.calculated([vs.Input("power factor", vs.Source("research"), "0.9")])
    outer = vs.calculated([vs.Input("reactive power", inner, "48 Mvar")])
    assert vs.is_assumed(outer) and vs.weakest([outer, vs.Source("user")]) is outer


def test_a_calculation_without_inputs_or_an_unknown_kind_is_refused():
    with pytest.raises(ValueError, match="input"):
        vs.calculated([])
    with pytest.raises(ValueError, match="source"):
        vs.Source("guess")
    with pytest.raises(ValueError, match="word"):
        vs.Source("library", word="Grid code")


@pytest.mark.parametrize(
    "word, reference, want",
    [
        ("client-supplied", None, vs.Source("user")),
        ("declared", None, vs.Source("user")),
        ("customised", None, vs.Source("user")),
        ("file", None, vs.Source("imported")),
        ("code", None, vs.Source("code")),
        ("extracted", None, vs.Source("code", unconfirmed=True)),
        ("measured", None, vs.Source("measured")),
        ("datasheet", DOC, vs.Source("library", word="Datasheet", reference=DOC)),
        # the app itself writes "datasheet" for an edited number, so without a reference it proves nothing (GK B)
        ("datasheet", None, vs.UNRECORDED),
        ("default", None, vs.Source("assumed")),
        ("no such word", None, vs.UNRECORDED),
        ("", None, vs.UNRECORDED),
        (None, None, vs.UNRECORDED),
        (float("nan"), None, vs.UNRECORDED),
    ],
)
def test_the_old_words_map_and_an_unknown_one_is_never_stronger(word, reference, want):
    assert vs.from_word(word, reference) == want
