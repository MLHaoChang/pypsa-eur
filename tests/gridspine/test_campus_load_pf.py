"""The power factor a drafted load gets when nobody gave one (LOAD-PF-1)."""
import pytest

from gridspine.ingest.campus import LOAD_KINDS, NOT_STATED
from gridspine.producers.campus import default_load_pf, state_default_load_pf


def _load(pf=0.95, source="assumed", **more):
    return {"kind": "load", "pf": {"value": pf, "source": source}, **more}


def _kind(value, source="template"):
    return {"load_kind": {"value": value, "source": source}}


@pytest.mark.parametrize("kind", [*LOAD_KINDS, NOT_STATED, None, "a kind of tomorrow"])
def test_only_an_it_load_is_at_0_98(kind):
    assert default_load_pf(kind) == (0.98 if kind == "it" else 0.95)


def test_the_default_follows_the_stated_kind_and_stays_assumed():
    units = {
        "IT": _load(**_kind("it")),
        "IT_BY_HAND": _load(**_kind("it", "user")),
        "PLAIN_TEXT": _load(load_kind="it"),
        "CHILLER": _load(0.98, **_kind("cooling")),
        "UNKNOWN": _load(),
        "OPEN": _load(**_kind(NOT_STATED, "user")),
    }
    state_default_load_pf(units)
    assert {u: s["pf"] for u, s in units.items()} == {
        u: {"value": v, "source": "assumed"}
        for u, v in {"IT": 0.98, "IT_BY_HAND": 0.98, "PLAIN_TEXT": 0.98,
                     "CHILLER": 0.95, "UNKNOWN": 0.95, "OPEN": 0.95}.items()
    }


@pytest.mark.parametrize("source", ["measured", "datasheet"])
def test_a_given_power_factor_and_other_plant_stay(source):
    units = {
        "IT": _load(0.9, source, **_kind("it")),
        "G1": {"kind": "genset", "pf": {"value": 0.8, "source": "assumed"}},
        "BARE": {"kind": "load"},
    }
    before = {u: {**s} for u, s in units.items()}
    state_default_load_pf(units)
    assert units == before
