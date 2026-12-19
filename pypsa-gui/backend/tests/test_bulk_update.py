"""
Characterization of PATCH /api/network/_bulk, written BEFORE the row-wise body
form is added (spec D9, D30).

The endpoint has zero coverage today and every guarantee below is load-bearing:
a partial application is unrecoverable, and the blank-to-sentinel rule is the
only thing that turns "the user cleared a bound" into PyPSA's ±inf rather than
a NaN the solver reads as missing.

Measured facts these tests depend on (PyPSA 1.1.2):
  * `e_sum_min` is a GENERATOR attribute (default -inf), not a Store one.
  * `lifetime` and `p_nom_max` both resolve to +inf when blanked, by two
    different branches of the same if/elif.
"""

from __future__ import annotations

import math

import pypsa
import pytest

from tests.conftest import build_network

BULK = "/api/network/_bulk"


@pytest.fixture
def net(install_network):
    """A two-generator network, installed as the live singleton."""
    n = build_network()
    install_network(n)
    return n


def test_rename_is_refused(client, net):
    r = client.patch(
        BULK,
        json={
            "component_class": "Generator",
            "names": ["gas"],
            "updates": {"name": "gas2"},
        },
    )
    assert r.status_code == 400
    assert "rename" in r.json()["detail"].lower()
    assert "gas" in net.generators.index


def test_unknown_name_rejects_the_whole_batch(client, net):
    before = float(net.generators.at["gas", "p_nom"])
    r = client.patch(
        BULK,
        json={
            "component_class": "Generator",
            "names": ["gas", "ghost"],
            "updates": {"p_nom": 999.0},
        },
    )
    assert r.status_code == 404
    assert "ghost" in r.json()["detail"]
    # The whole batch is refused — "gas" must be untouched.
    assert float(net.generators.at["gas", "p_nom"]) == before


def test_unknown_column_is_400(client, net):
    r = client.patch(
        BULK,
        json={
            "component_class": "Generator",
            "names": ["gas"],
            "updates": {"p_min_pu ": 0.5},  # trailing space, a real typo
        },
    )
    assert r.status_code == 400
    assert "no column" in r.json()["detail"].lower()


def test_unknown_component_class_is_400(client, net):
    r = client.patch(
        BULK,
        json={
            "component_class": "Widget",
            "names": ["gas"],
            "updates": {"p_nom": 1.0},
        },
    )
    assert r.status_code == 400
    assert "Widget" in r.json()["detail"]


def test_transient_rows_are_409(client, net, monkeypatch):
    from services.pypsa_service import PyPSAService

    monkeypatch.setattr(
        PyPSAService,
        "get_transient_rows",
        staticmethod(lambda cls: {"gas"} if cls == "Generator" else set()),
    )
    r = client.patch(
        BULK,
        json={
            "component_class": "Generator",
            "names": ["gas"],
            "updates": {"p_nom": 1.0},
        },
    )
    assert r.status_code == 409
    assert "scaffolding" in r.json()["detail"].lower()


@pytest.mark.parametrize(
    "col,expected",
    [
        ("p_nom_max", math.inf),  # endswith("_max")
        ("lifetime", math.inf),  # == "lifetime"
        ("e_sum_min", -math.inf),  # == "e_sum_min"
    ],
)
def test_blanking_a_bound_writes_its_sentinel(client, net, col, expected):
    r = client.patch(
        BULK,
        json={
            "component_class": "Generator",
            "names": ["gas"],
            "updates": {col: None},
        },
    )
    assert r.status_code == 200
    assert float(net.generators.at["gas", col]) == expected


def test_blanking_a_finite_default_numeric_writes_that_default(client, net):
    """Blanking `p_nom` writes 0.0 — its PyPSA CLASS DEFAULT — not NaN.

    This test characterized NaN when it was written, and master's Phase 12g
    deliberately changed that: NaN is not a valid "unset" sentinel for an
    attribute whose PyPSA default is finite, because PyPSA does not fall back
    to the default, it drops the term or masks the constraint that reads it.
    `Generator.p_nom` defaults to 0.0, so 0.0 is what "unset" means here, and
    the route now reads it from PyPSA's own metadata rather than assuming.

    The NaN path still exists and is still characterized — see
    `test_blanking_a_ramp_limit_writes_nan` below — for attributes whose class
    default IS NaN, where masking the row is the documented way to say "no
    limit". That is the distinction Phase 12g drew, and this pair pins it.
    """
    r = client.patch(
        BULK,
        json={
            "component_class": "Generator",
            "names": ["gas"],
            "updates": {"p_nom": None},
        },
    )
    assert r.status_code == 200
    assert float(net.generators.at["gas", "p_nom"]) == 0.0


def test_blanking_a_ramp_limit_writes_nan(client, net):
    """The other half of Phase 12g's distinction: `ramp_limit_up`'s class
    default IS NaN, and PyPSA masking the ramp row is the documented way to
    say "this unit has no ramp limit" — so blanking it still writes NaN."""
    r = client.patch(
        BULK,
        json={
            "component_class": "Generator",
            "names": ["gas"],
            "updates": {"ramp_limit_up": None},
        },
    )
    assert r.status_code == 200
    assert math.isnan(float(net.generators.at["gas", "ramp_limit_up"]))


def test_empty_string_takes_the_same_blank_path_as_null(client, net):
    r = client.patch(
        BULK,
        json={
            "component_class": "Generator",
            "names": ["gas"],
            "updates": {"p_nom_max": ""},
        },
    )
    assert r.status_code == 200
    assert math.isinf(float(net.generators.at["gas", "p_nom_max"]))


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("true", True),
        ("True", True),
        ("1", True),
        ("yes", True),
        ("false", False),
        ("FALSE", False),
        ("0", False),
        ("no", False),
    ],
)
def test_boolean_strings_coerce_case_insensitively(client, net, raw, expected):
    r = client.patch(
        BULK,
        json={
            "component_class": "Generator",
            "names": ["gas"],
            "updates": {"p_nom_extendable": raw},
        },
    )
    assert r.status_code == 200
    assert bool(net.generators.at["gas", "p_nom_extendable"]) is expected


def test_non_numeric_into_a_numeric_column_is_400(client, net):
    before = float(net.generators.at["gas", "p_nom"])
    r = client.patch(
        BULK,
        json={
            "component_class": "Generator",
            "names": ["gas"],
            "updates": {"p_nom": "12o0"},
        },
    )
    assert r.status_code == 400
    assert "non-numeric" in r.json()["detail"].lower()
    assert float(net.generators.at["gas", "p_nom"]) == before


def test_inf_string_is_accepted_by_float(client, net):
    # The grid sends the STRING "inf" for an infinity token (spec D12); this
    # pins that the endpoint's float(value) already parses it, so D12 needs no
    # backend change.
    r = client.patch(
        BULK,
        json={
            "component_class": "Generator",
            "names": ["gas"],
            "updates": {"p_nom_max": "inf"},
        },
    )
    assert r.status_code == 200
    assert math.isinf(float(net.generators.at["gas", "p_nom_max"]))


def test_number_into_a_string_column_is_cast_to_str(client, net):
    r = client.patch(
        BULK,
        json={
            "component_class": "Generator",
            "names": ["gas"],
            "updates": {"carrier": 42},
        },
    )
    assert r.status_code == 200
    assert net.generators.at["gas", "carrier"] == "42"


def test_setting_carrier_creates_the_carrier_row(client, net):
    r = client.patch(
        BULK,
        json={
            "component_class": "Generator",
            "names": ["gas"],
            "updates": {"carrier": "brand_new_carrier"},
        },
    )
    assert r.status_code == 200
    assert "brand_new_carrier" in net.carriers.index


def test_one_call_writes_exactly_one_changelog_entry(client, net):
    # The log is a process-global deque capped at 500, so count new ids, not length.
    top = max((e["id"] for e in client.get("/api/changelog/").json()), default=0)
    r = client.patch(
        BULK,
        json={
            "component_class": "Generator",
            "names": ["gas", "solar"],
            "updates": {"p_nom": 123.0, "marginal_cost": 7.0},
        },
    )
    assert r.status_code == 200
    entries = client.get("/api/changelog/").json()
    # Two rows and two fields, still exactly ONE audit entry.
    assert len([e for e in entries if e["id"] > top]) == 1


def test_response_reports_row_count_and_field_names(client, net):
    r = client.patch(
        BULK,
        json={
            "component_class": "Generator",
            "names": ["gas", "solar"],
            "updates": {"p_nom": 5.0},
        },
    )
    assert r.status_code == 200
    assert r.json() == {"updated": 2, "fields": ["p_nom"]}


def test_every_named_row_receives_the_value(client, net):
    r = client.patch(
        BULK,
        json={
            "component_class": "Generator",
            "names": ["gas", "solar"],
            "updates": {"p_nom": 77.0},
        },
    )
    assert r.status_code == 200
    assert float(net.generators.at["gas", "p_nom"]) == 77.0
    assert float(net.generators.at["solar", "p_nom"]) == 77.0


def test_empty_names_and_empty_updates_are_400(client, net):
    assert (
        client.patch(
            BULK,
            json={
                "component_class": "Generator",
                "names": [],
                "updates": {"p_nom": 1.0},
            },
        ).status_code
        == 400
    )
    assert (
        client.patch(
            BULK,
            json={
                "component_class": "Generator",
                "names": ["gas"],
                "updates": {},
            },
        ).status_code
        == 400
    )


# ── The additive row-wise form (spec D9) ─────────────────────────────────────


def test_row_form_writes_a_different_value_per_row(client, net):
    r = client.patch(
        BULK,
        json={
            "component_class": "Generator",
            "rows": [
                {"name": "gas", "updates": {"p_nom": 11.0}},
                {"name": "solar", "updates": {"p_nom": 22.0}},
            ],
        },
    )
    assert r.status_code == 200
    assert float(net.generators.at["gas", "p_nom"]) == 11.0
    assert float(net.generators.at["solar", "p_nom"]) == 22.0


def test_row_form_reports_the_union_of_columns(client, net):
    r = client.patch(
        BULK,
        json={
            "component_class": "Generator",
            "rows": [
                {"name": "gas", "updates": {"p_nom": 1.0}},
                {"name": "solar", "updates": {"marginal_cost": 2.0}},
            ],
        },
    )
    assert r.status_code == 200
    assert r.json() == {"updated": 2, "fields": ["marginal_cost", "p_nom"]}


def test_row_form_writes_exactly_one_changelog_entry(client, net):
    # The log is a process-global deque capped at 500, so count new ids, not length.
    top = max((e["id"] for e in client.get("/api/changelog/").json()), default=0)
    r = client.patch(
        BULK,
        json={
            "component_class": "Generator",
            "rows": [
                {"name": "gas", "updates": {"p_nom": 1.0}},
                {"name": "solar", "updates": {"p_nom": 2.0}},
            ],
        },
    )
    assert r.status_code == 200
    entries = client.get("/api/changelog/").json()
    assert len([e for e in entries if e["id"] > top]) == 1
    assert "2 row(s)" in entries[0]["description"]


def test_row_form_refuses_the_whole_batch_on_an_unknown_name(client, net):
    before = float(net.generators.at["gas", "p_nom"])
    r = client.patch(
        BULK,
        json={
            "component_class": "Generator",
            "rows": [
                {"name": "gas", "updates": {"p_nom": 999.0}},
                {"name": "ghost", "updates": {"p_nom": 999.0}},
            ],
        },
    )
    assert r.status_code == 404
    assert float(net.generators.at["gas", "p_nom"]) == before


def test_row_form_refuses_an_unknown_column(client, net):
    r = client.patch(
        BULK,
        json={
            "component_class": "Generator",
            "rows": [{"name": "gas", "updates": {"nope": 1.0}}],
        },
    )
    assert r.status_code == 400
    assert "no column" in r.json()["detail"].lower()


def test_row_form_refuses_a_rename(client, net):
    r = client.patch(
        BULK,
        json={
            "component_class": "Generator",
            "rows": [{"name": "gas", "updates": {"name": "gas2"}}],
        },
    )
    assert r.status_code == 400
    assert "rename" in r.json()["detail"].lower()


def test_row_form_applies_the_same_blank_sentinels(client, net):
    r = client.patch(
        BULK,
        json={
            "component_class": "Generator",
            "rows": [
                {"name": "gas", "updates": {"p_nom_max": None}},
                {"name": "solar", "updates": {"e_sum_min": None}},
            ],
        },
    )
    assert r.status_code == 200
    assert math.isinf(float(net.generators.at["gas", "p_nom_max"]))
    assert float(net.generators.at["solar", "e_sum_min"]) == -math.inf


def test_row_form_rejects_a_non_numeric_value_whole_batch(client, net):
    before = float(net.generators.at["gas", "p_nom"])
    r = client.patch(
        BULK,
        json={
            "component_class": "Generator",
            "rows": [
                {"name": "gas", "updates": {"p_nom": 5.0}},
                {"name": "solar", "updates": {"p_nom": "12o0"}},
            ],
        },
    )
    assert r.status_code == 400
    # Nothing applied — coercion runs before the lock, so "gas" is untouched.
    assert float(net.generators.at["gas", "p_nom"]) == before


def test_row_form_rejects_a_duplicate_name(client, net):
    r = client.patch(
        BULK,
        json={
            "component_class": "Generator",
            "rows": [
                {"name": "gas", "updates": {"p_nom": 1.0}},
                {"name": "gas", "updates": {"p_nom": 2.0}},
            ],
        },
    )
    assert r.status_code == 400
    assert "duplicate" in r.json()["detail"].lower()


def test_sending_both_forms_is_refused(client, net):
    r = client.patch(
        BULK,
        json={
            "component_class": "Generator",
            "names": ["gas"],
            "updates": {"p_nom": 1.0},
            "rows": [{"name": "solar", "updates": {"p_nom": 2.0}}],
        },
    )
    assert r.status_code == 400


def test_row_form_rejects_an_empty_rows_list(client, net):
    assert (
        client.patch(
            BULK,
            json={
                "component_class": "Generator",
                "rows": [],
            },
        ).status_code
        == 400
    )


def test_row_form_creates_a_carrier_it_introduces(client, net):
    r = client.patch(
        BULK,
        json={
            "component_class": "Generator",
            "rows": [{"name": "gas", "updates": {"carrier": "row_form_carrier"}}],
        },
    )
    assert r.status_code == 200
    assert "row_form_carrier" in net.carriers.index


def test_carrier_class_is_bulk_editable(client, install_network):
    # D16 absorbs the Carriers tab into the shared grid, which requires that
    # Carrier is a valid component_class here. It already is.
    n = pypsa.Network()
    n.add("Carrier", "gas", co2_emissions=0.2)
    install_network(n)
    r = client.patch(
        BULK,
        json={
            "component_class": "Carrier",
            "names": ["gas"],
            "updates": {"co2_emissions": 0.5},
        },
    )
    assert r.status_code == 200
    assert float(n.carriers.at["gas", "co2_emissions"]) == 0.5
