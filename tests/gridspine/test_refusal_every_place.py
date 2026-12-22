# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
A wrong value anywhere in a user-written campus file, asset library or
grid-code profile is refused by name, in a short text.
"""

import copy
import datetime
import itertools

import pandas as pd
import pytest
import yaml

from gridspine.ingest.campus import build_campus
from gridspine.schema.contracts import ContractError
from gridspine.schema.network import validate_canonical
from gridspine.templates import campus_assets
from gridspine.templates.campus_assets import DEFAULT_PATH, KINDS, load_asset_library
from gridspine.templates.grid_codes import load_grid_code, validate_profile
from tests.gridspine.test_campus import t
from tests.gridspine.test_campus_island import island_campus

#: No refusal of one wrong value is longer than this.
LONGEST = 1500


def nested(levels=3, width=10):
    v = "0123456789"
    for _ in range(levels):
        v = [v] * width
    return v


WRONG = {
    "nested": nested(),
    "mapping": {"a": nested(), "b": 1},
    "nested value": {"value": nested(), "source": "assumed"},
    "nested source": {"value": 1.0, "source": nested()},
    "huge": 10**400,
    "huge value": {"value": 10**400, "source": "assumed"},
    "list source": {"value": 1.0, "source": ["assumed"]},
    "text": "x" * 5000,
    "none": None,
    "true": True,
    "date": datetime.date(2030, 1, 1),
    "nan": float("nan"),
}


def full_campus():
    s = island_campus()
    c = s["campus"]
    c["buses"]["MV1C"] = {"vn_kv": 20.0, "ik_rated_ka": t(25.0), "pypsa_name": "mv"}
    c["pcc"].update(
        p_connection_mw=t(60.0),
        sk_normal_mva=t(2500.0),
        rx_normal=t(0.1),
        tie_normally_open=False,
        plant={"unit": "PV1", "transformer": "TR2"},
    )
    c["cables"]["CB1"].update(
        parallel=1,
        r0_ohm_per_km=t(0.3),
        x0_ohm_per_km=t(0.4),
        c0_nf_per_km=t(300.0),
        r_basis="dc20_al",
        existing=True,
        library_id="cab",
        commissioning_year=t(2030),
    )
    c["cables"]["CB2"] = {**copy.deepcopy(c["cables"]["CB1"]), "from_bus": "MV1C"}
    c["series_capacitors"] = {
        "SC1": {
            "from_bus": "MV1",
            "to_bus": "MV1C",
            "k": t(0.2),
            "line": "CB2",
            "protection": "none",
        }
    }
    c["transformers"]["TR1"].update(
        vector_group="YNyn0",
        tap={
            "changer": "on_load",
            "side": "hv",
            "neutral": 0,
            "min": -9,
            "max": 9,
            "step_percent": t(1.25),
            "pos": 1,
        },
    )
    c["compensation"] = [
        {
            "name": "CAP1",
            "kind": "capacitor_bank",
            "bus": "MV2",
            "q_mvar": t(5.0),
            "steps": 2,
        }
    ]
    c["earthing_transformers"] = {
        "ET1": {"bus": "MV2", "x0_ohm": t(10.0), "r_n_ohm": t(5.0)}
    }
    c["relays"] = [
        {
            "name": "R1",
            "branch": "CB1",
            "fault_bus": "MV2",
            "timing": "instantaneous",
            "i_pickup_ka": t(2.0),
            "t_min_s": t(0.05),
        }
    ]
    c["units"]["GEN1"]["torsional_modes_hz"] = [t(18.0)]
    c["units"]["PV1"].update(pypsa_name="pv", pypsa_share=1.0)
    c["vendor_models"] = {
        "bess": {
            "file": "a.dyr",
            "tool": "psse",
            "model": "M",
            "version": "1",
            "sha256": "ab" * 32,
        }
    }
    return s


def paths(v, at=()):
    """The place of every value in ``v``, the outermost left out."""
    for k, x in (
        v.items()
        if isinstance(v, dict)
        else enumerate(v)
        if isinstance(v, list)
        else ()
    ):
        yield (*at, k)
        yield from paths(x, (*at, k))


def with_value(spec, path, value):
    out = copy.deepcopy(spec)
    v = out
    for k in path[:-1]:
        v = v[k]
    v[path[-1]] = value
    return out


def check_every_place(spec, wrongs, check, places=None):
    """
    ``check`` takes or refuses the next of ``wrongs`` at every place of
    ``spec``, always as a short ``ContractError``.
    """
    check(copy.deepcopy(spec))
    refused, bad = 0, []
    for path, wrong in zip(
        paths(spec) if places is None else places, itertools.cycle(wrongs)
    ):
        try:
            check(with_value(spec, path, wrong))
        except ContractError as exc:
            refused += 1
            if len(str(exc)) > LONGEST:
                bad.append((path, len(str(exc))))
        except Exception as exc:  # noqa: BLE001 - any other error is the finding
            bad.append((path, f"{type(exc).__name__}: {str(exc)[:80]}"))
    assert not bad, bad
    assert refused


#: Built like another entry of the same campus, so their fields add nothing.
_TWINS = {("transformers", "TR2"), ("units", "GEN2"), ("cables", "CB2")}


@pytest.mark.parametrize(
    "wrongs", [[WRONG["nested"]], list(WRONG.values())], ids=["nested", "each in turn"]
)
def test_a_wrong_value_anywhere_in_a_campus_is_refused_by_name_in_a_short_text(wrongs):
    """A build takes about 0.1 s, so the values take turns over the places."""
    spec = full_campus()
    check_every_place(
        spec,
        wrongs,
        build_campus,
        [p for p in paths(spec) if p[1:3] not in _TWINS or len(p) == 3],
    )


@pytest.mark.parametrize("wrong", WRONG.values(), ids=WRONG)
def test_a_wrong_value_anywhere_in_an_asset_library_is_refused_by_name_in_a_short_text(
    wrong, tmp_path, monkeypatch
):
    raw = yaml.safe_load(DEFAULT_PATH.read_text())
    small = {**raw, **{k: raw[k][:1] for k in KINDS}}
    path = tmp_path / "library.yaml"
    path.write_text("")

    def check(data):
        monkeypatch.setattr(
            campus_assets, "load_yaml", lambda _text: data
        )  # the value itself, not its text
        load_asset_library(path)

    check_every_place(small, [wrong], check)


@pytest.mark.parametrize("wrong", WRONG.values(), ids=WRONG)
@pytest.mark.parametrize("name", ["eu_rfg_dcc_ce", "sagc_assumed"])
def test_a_wrong_value_anywhere_in_a_grid_code_is_refused_by_name_in_a_short_text(
    name, wrong
):
    check_every_place(
        load_grid_code(name), [wrong], lambda p: validate_profile("mine", p)
    )


@pytest.mark.parametrize(
    ("change", "text"),
    [
        (
            {"vm_pu": 1.0},
            "pcc.PCC.vm_pu must be a mapping with 'value' and 'source', got 1.0",
        ),
        (
            {"vm_pu": {"value": 1.0}},
            "pcc.PCC.vm_pu must be a mapping with 'value' and 'source', got {'value': 1.0}",
        ),
        (
            {"vm_pu": t(1.0, "guess")},
            "pcc.PCC.vm_pu has unknown source 'guess'; allowed ['assumed', 'datasheet', 'measured']",
        ),
        ({"vm_pu": t("1.0")}, "pcc.PCC.vm_pu value must be a finite number, got '1.0'"),
        (
            {"vm_pu": t(10**400)},
            "pcc.PCC.vm_pu value must be a finite number, got a whole number of about 401 digits",
        ),
        (
            {"tie_normally_open": "yes"},
            "pcc.tie_normally_open must be true or false, got 'yes'",
        ),
        ({"vn_kv": [110]}, "pcc.vn_kv must be a number, got [110]"),
        ({"bus": ["PCC"]}, "pcc.bus must be a name, got ['PCC']"),
        ({"extra": 1, 7: 2}, "pcc: unknown field(s) [7, 'extra']; allowed "),
    ],
)
def test_a_refusal_prints_a_small_value_as_it_is(change, text):
    s = full_campus()
    s["campus"]["pcc"].update(change)
    with pytest.raises(ContractError) as exc:
        build_campus(s)
    assert str(exc.value).startswith(text)


def test_a_campus_without_units_is_refused():
    s = full_campus()
    s["campus"]["units"] = {}
    with pytest.raises(ContractError, match="campus.units: needs at least one unit"):
        build_campus(s)


def test_a_nominal_voltage_written_as_text_is_still_read():
    s = full_campus()
    s["campus"]["pcc"]["vn_kv"] = "110.0"
    assert build_campus(s).net.bus.vn_kv.iloc[0] == 110.0


def test_an_order_with_thousands_of_digits_is_refused_by_name():
    p = load_grid_code("eu_rfg_dcc_ce")
    p["harmonic_limits_pct"] = {
        "clause": "c",
        "source": "assumed",
        "orders": {"9" * 5000: 1.0},
    }
    with pytest.raises(
        ContractError, match="harmonic_limits_pct.orders has order '999"
    ) as exc:
        validate_profile("mine", p)
    assert len(str(exc.value)) < LONGEST


def test_every_wrong_bus_name_is_listed_and_a_long_one_by_its_start():
    names = [f"a_name_too_long_{i:03}" for i in range(150)]
    with pytest.raises(ContractError) as exc:
        validate_canonical(pd.Series([*names, "z" * 101, "y" * 100]), pd.Series(["U1"]))
    assert str(exc.value).endswith(str([*names, "y" * 100, "z" * 100 + "..."]))


@pytest.mark.parametrize(
    "value",
    [float("nan"), float("inf"), float("-inf"), ".nan", 0, -110.0, 10**400],
    ids=["nan", "inf", "-inf", "text", "zero", "negative", "401 digits"],
)
def test_a_nominal_voltage_that_is_no_positive_number_is_refused_by_name(value):
    s = full_campus()
    s["campus"]["pcc"]["vn_kv"] = value
    with pytest.raises(ContractError, match=r"^pcc.vn_kv must be ") as exc:
        build_campus(s)
    assert len(str(exc.value)) < 200
    s = full_campus()
    bus = next(iter(s["campus"]["buses"]))
    s["campus"]["buses"][bus]["vn_kv"] = value
    with pytest.raises(ContractError, match=rf"^buses.{bus}: .*vn_kv") as exc:
        build_campus(s)
    assert len(str(exc.value)) < 200


@pytest.mark.parametrize("year", [10**400, 10**2000, 0, -1, True, 2025.0, "2025"])
def test_a_price_year_that_is_no_plain_whole_number_is_refused(tmp_path, year):
    raw = yaml.safe_load(DEFAULT_PATH.read_text())
    path = tmp_path / "library.yaml"
    path.write_text(yaml.safe_dump({**raw, "price_year": year}))
    with pytest.raises(ContractError, match="price_year must be a positive whole") as e:
        load_asset_library(path)
    assert len(str(e.value)) < 200


@pytest.mark.parametrize(
    ("path", "value", "text"),
    [
        ("relays.0.branch", "X", "relays.R1: branch 'X' is not a cable or"),
        ("relays.0.fault_bus", "X", "relays.R1: fault_bus 'X' is not a campus bus"),
        ("relays.0.timing", "late", "relays.R1.timing is 'late'; allowed "),
        (
            "units.PV1.pypsa_share",
            0,
            "units.PV1.pypsa_share must be a number in (0, 1]",
        ),
        ("units.PV1.pypsa_share", 1.1, "units.PV1.pypsa_share must be a number in "),
        ("cables.CB1.library_id", "", "cables.CB1.library_id must be a non-empty"),
        ("transformers.TR1.earthing_hv", "x", "transformers.TR1.earthing_hv is 'x'; "),
        ("extra", 1, "campus: unknown key(s) ['extra']; allowed "),
        (
            "island.bridge_s",
            t(1.0, "guess"),
            "campus.island.bridge_s has unknown source",
        ),
        (
            "island.pickup_blocks",
            t([25.0, 0.0]),
            "every entry must be positive MW, got ",
        ),
        (
            "island.scenarios",
            {"seamless": 1},
            ".scenarios must be a non-empty list of ",
        ),
        (
            "island.scenarios",
            ["seamless"] * 2,
            ".scenarios must be a non-empty list of ",
        ),
        ("units.BESS1.island.preset", ["a"], ".preset is ['a']; allowed "),
        ("units.GEN1.torsional_modes_hz", [t(18.0, "guess")], "unknown source 'guess'"),
        (
            "units.GEN1.torsional_modes_hz",
            [t(50.0)],
            "must be a finite frequency in (0",
        ),
        ("vendor_models", {"x": {}}, "unknown unit kind 'x'; allowed "),
        ("vendor_models.bess.extra", 1, "unknown field(s) ['extra']; allowed "),
    ],
)
def test_each_check_of_a_campus_names_the_place_and_the_value(path, value, text):
    s = full_campus()
    at = s["campus"]
    *parents, last = path.split(".")
    for k in parents:
        at = at[int(k) if isinstance(at, list) else k]
    at[last] = value
    with pytest.raises(ContractError) as exc:
        build_campus(s)
    assert text in str(exc.value)


def test_the_name_of_a_campus_is_kept_and_has_a_default():
    s = full_campus()
    s["campus"]["name"] = "MINE"
    assert build_campus(s).net.name == "MINE"
    del s["campus"]["name"]
    assert build_campus(s).net.name == "CAMPUS"
