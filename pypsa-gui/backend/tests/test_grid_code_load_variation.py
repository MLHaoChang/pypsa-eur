"""Grid-code keys for load variation (asset-sizing loop AS-08)."""
import copy

import pytest

from gridspine.schema.contracts import ContractError
from gridspine.templates import grid_codes as G

NEW_KEYS = ("load_ramp_mw_per_min", "load_variation_limit", "lcl_ride_through_band", "stage1_ds_over_ssc_pct",
            "ride_through_transfer_counts")
SHIPPED = ("eu_rfg_dcc_ce", "generic_assumed", "us_ieee2800_nerc")


def _lim(**kw):
    return {"clause": "generic engineering", "source": "assumed", **kw}


def _profile(**over):
    p = copy.deepcopy(G.load_grid_code("generic_assumed", raw=True))
    for k in NEW_KEYS:
        p.pop(k, None)
    p.update(over)
    return p


@pytest.mark.parametrize("name", SHIPPED)
def test_shipped_profiles_load(name):
    assert G.load_grid_code(name)["name"] == name


@pytest.mark.parametrize("key,lim", [
    ("load_ramp_mw_per_min", _lim(value=30)),
    ("load_variation_limit", _lim(value=10, window_s=5)),
    ("lcl_ride_through_band", _lim(v_min=0.8, v_max=1.1, duration_s=1)),
    ("stage1_ds_over_ssc_pct", _lim(value=0.4, r_max_per_min=10)),
    ("ride_through_transfer_counts", _lim(value=False)),
])
def test_schema_accepts(key, lim):
    assert G.validate_profile("p", _profile(**{key: lim}))[key] == lim


@pytest.mark.parametrize("key,lim", [
    ("load_ramp_mw_per_min", _lim(value=0)),
    ("load_ramp_mw_per_min", _lim(value="fast")),
    ("load_variation_limit", _lim(value=10)),                       # no window
    ("load_variation_limit", _lim(value=10, window_s=0)),
    ("lcl_ride_through_band", _lim(v_min=1.2, v_max=1.1, duration_s=1)),
    ("lcl_ride_through_band", _lim(v_min=0.8, v_max=1.1)),          # no duration
    ("stage1_ds_over_ssc_pct", _lim(value=-1, r_max_per_min=10)),
    ("stage1_ds_over_ssc_pct", _lim(value=0.4)),                    # no rate band
    ("ride_through_transfer_counts", _lim(value="yes")),
    ("load_ramp_mw_per_min", {"value": 30}),                        # no clause or tag
])
def test_schema_rejects(key, lim):
    with pytest.raises(ContractError):
        G.validate_profile("p", _profile(**{key: lim}))


def test_missing_keys_fall_back_to_marked_default():
    lv = G.load_variation_limits(_profile())
    assert set(lv) == set(NEW_KEYS)
    for k, v in lv.items():
        assert v["defaulted"] is True
        assert v["source"] == "assumed"


def test_set_key_is_not_defaulted():
    lv = G.load_variation_limits(_profile(load_ramp_mw_per_min=_lim(value=7)))
    assert lv["load_ramp_mw_per_min"]["value"] == 7
    assert lv["load_ramp_mw_per_min"]["defaulted"] is False


def test_new_values_are_assumed_and_cited():
    for name in SHIPPED:
        p = G.load_grid_code(name)
        for k in NEW_KEYS:
            if k in p:
                assert p[k]["source"] == "assumed"
                assert p[k]["clause"]


def test_transfer_warning_follows_key():
    assert G.ride_through_transfer_warning(_profile(ride_through_transfer_counts=_lim(value=True))) is None
    for p in (_profile(ride_through_transfer_counts=_lim(value=False)), _profile()):
        w = G.ride_through_transfer_warning(p)
        assert w and "ride-through" in w


def test_pre_existing_keys_are_unchanged():
    import yaml
    from pathlib import Path

    frozen = yaml.safe_load((Path(__file__).parent / "data" / "grid_codes_before_as08.yaml").read_text())["profiles"]
    for name, before in frozen.items():
        after = {k: v for k, v in G.load_grid_code(name, raw=True).items() if k not in NEW_KEYS}
        if name == "eu_rfg_dcc_ce":
            after = _without_the_scope_sentences(after)
        assert after == {k: v for k, v in before.items()}, name


#: Added to the EU profile's clauses by #3604 (library review G3, G4): whom the DCC binds, and that the RfG leaves
#: storage out. The frozen file stays as it was; these two sentences and the profile's ``notes`` are taken out
#: here, so every value and every other word stays pinned against it.
_SCOPE = ("; the DCC binds new sites connected to the transmission system (Art. 3(1)); on a distribution grid the "
          "value is indicative and the national rule decides")
#: On the three limits that rest on the RfG too, the sentence that the one before is the demand side.
_RFG_SIDE = ("; that is the demand side: the RfG binds generating modules from type A on any grid (Art. 13(1)(a))",
             "; that is the demand side: the RfG binds type D generating modules on any grid (Art. 16(2)(a))")
_STORAGE = ("; for PV; the RfG leaves storage out (Art. 3(2)(d), except pump storage), so for the battery the national "
            "rule decides and this is the nearest analogue")


def _without_the_scope_sentences(profile: dict) -> dict:
    def strip(v):
        if isinstance(v, dict):
            return {k: strip(x) for k, x in v.items()}
        if isinstance(v, list):
            return [strip(x) for x in v]
        if isinstance(v, str):
            for sentence in (*_RFG_SIDE, _SCOPE, _STORAGE):
                v = v.removesuffix(sentence)
        return v

    seen = str(profile).count(_SCOPE), str(profile).count(_STORAGE), *(str(profile).count(s) for s in _RFG_SIDE)
    assert seen == (4, 3, 1, 2), seen  # exactly the seven clauses of #3604
    return strip({k: v for k, v in profile.items() if k != "notes"})


def test_raw_names_1_asset_names_helper():
    from services.adequacy.grid_readiness import _asset_names

    assert _asset_names(["bess_new", "ups_battery"]) == "“BESS new”, “UPS battery”"
