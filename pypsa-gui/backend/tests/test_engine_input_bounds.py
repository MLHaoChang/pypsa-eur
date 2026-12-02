"""The engine inputs the catalogue offers for load flow are bounded on every write path
(expert-catalogue 10): a zero reactance, a fractional circuit count, a tap side beyond 0/1,
an inverted voltage band and an unknown type are refused with one text, whichever way they arrive."""

from __future__ import annotations

import pandas as pd
import pypsa
import pytest
from fastapi import HTTPException

from services import chat_tools, project_registry
from services.asset_schema import ranges as R
from services.pypsa_service import PyPSAService


@pytest.fixture
def world(client, session_ctx, install_network):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2026-01-01", periods=2, freq="h"))
    n.add("Bus", "B1", v_nom=110, v_mag_pu_min=0.9, v_mag_pu_max=1.1)
    n.add("Bus", "B2", v_nom=110)
    n.add("Line", "L1", bus0="B1", bus1="B2", x=0.1, r=0.01, s_nom=100)
    n.add("Transformer", "T1", bus0="B1", bus1="B2", x=0.1, s_nom=100)
    install_network(n)
    assert client.post("/api/projects/Bound World").status_code == 200
    ctx = session_ctx(client)
    binding = PyPSAService.bind_request_context(ctx)
    cell = PyPSAService.bind_turn_cell()
    try:
        with chat_tools._acting() as (db, user):
            project_registry.resolve_project(db, user, "Bound World")
        yield
    finally:
        PyPSAService._turn_cell.reset(cell)
        PyPSAService.reset_request_context(binding)


#: (class, name, REST collection, attrs, text the refusal holds)
BAD = {
    "line x=0": ("Line", "L1", "lines", {"x": 0}, "Reactance must not be 0"),
    "transformer x=0": (
        "Transformer",
        "T1",
        "transformers",
        {"x": 0},
        "Reactance must not be 0",
    ),
    "num_parallel 0": (
        "Line",
        "L1",
        "lines",
        {"num_parallel": 0},
        "whole number above 0",
    ),
    "num_parallel 1.5": (
        "Line",
        "L1",
        "lines",
        {"num_parallel": 1.5},
        "whole number above 0",
    ),
    "num_parallel -1": (
        "Transformer",
        "T1",
        "transformers",
        {"num_parallel": -1},
        "whole number above 0",
    ),
    "s_max_pu 0": ("Line", "L1", "lines", {"s_max_pu": 0}, "more than 0"),
    "tap_side 2": (
        "Transformer",
        "T1",
        "transformers",
        {"tap_side": 2},
        "0 (the HV winding) or 1 (the LV winding)",
    ),
    "tap_side 0.5": (
        "Transformer",
        "T1",
        "transformers",
        {"tap_side": 0.5},
        "0 (the HV winding) or 1 (the LV winding)",
    ),
    "tap_position 1.5": (
        "Transformer",
        "T1",
        "transformers",
        {"tap_position": 1.5},
        "whole number",
    ),
    "v_max 0": ("Bus", "B2", "buses", {"v_mag_pu_max": 0}, "more than 0"),
    "v_min above v_max": (
        "Bus",
        "B1",
        "buses",
        {"v_mag_pu_min": 1.2},
        "must not exceed",
    ),
    "line type unknown": (
        "Line",
        "L1",
        "lines",
        {"type": "nope"},
        "standard line types",
    ),
}

PATHS = (
    "chat update",
    "chat bulk",
    "preview update",
    "preview bulk",
    "rest bulk",
    "rest bulk rows",
)


def _call(client, path, cls, name, collection, attrs):
    from harness import edit_card

    if cls == "Transformer" and path in ("chat update", "preview update"):
        attrs = {"bus0": "B1", "bus1": "B2", **attrs}
    if path == "chat update":
        return lambda: chat_tools.update_component(cls, name, attrs=attrs)
    if path == "chat bulk":
        return lambda: chat_tools.bulk_update_components(cls, [name], attrs)
    if path == "preview update":
        return lambda: edit_card.preview(
            "update_component", {"component_class": cls, "name": name, "attrs": attrs}
        )
    if path == "preview bulk":
        return lambda: edit_card.preview(
            "bulk_update_components",
            {"component_class": cls, "names": [name], "updates": attrs},
        )
    body = {"component_class": cls}
    if path == "rest bulk":
        body |= {"names": [name], "updates": attrs}
    else:
        body |= {"rows": [{"name": name, "updates": attrs}]}
    return lambda: client.patch("/api/network/_bulk", json=body)


def _refusal(out) -> str:
    if hasattr(out, "status_code"):
        assert out.status_code == 422, out.text
        detail = out.json()["detail"]
    else:  # pragma: no cover - the chat tools raise
        pytest.fail(f"accepted: {out!r}")
    assert detail["error_kind"] == R.ERROR_KIND, detail
    return detail["message"]


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("case", sorted(BAD))
def test_every_write_path_refuses_a_bad_engine_input(client, world, case, path):
    cls, name, collection, attrs, text = BAD[case]
    call = _call(client, path, cls, name, collection, attrs)
    from pydantic import ValidationError

    try:
        out = call()
    except (
        ValidationError
    ) as exc:  # a fractional integer field fails the model before the validator
        assert case in ("tap_side 0.5", "tap_position 1.5"), exc
        return
    except HTTPException as exc:
        assert exc.status_code == 422, exc.detail
        assert exc.detail["error_kind"] == R.ERROR_KIND, exc.detail
        message = exc.detail["message"]
    else:
        message = _refusal(out)
    assert text in message, message
    n = PyPSAService.get_network()
    frame = getattr(n, collection)
    for key, value in attrs.items():
        assert frame.at[name, key] != value


@pytest.mark.parametrize("case", sorted(BAD))
def test_rest_put_refuses_a_bad_engine_input(client, world, case):
    cls, name, collection, attrs, text = BAD[case]
    base = {"name": name}
    if collection != "buses":
        base |= {"bus0": "B1", "bus1": "B2"}
    r = client.put(f"/api/network/{collection}/{name}", json=base | attrs)
    assert r.status_code == 422, r.text
    if case in (
        "tap_side 0.5",
        "tap_position 1.5",
    ):  # the model's own integer check answers before the validator
        return
    assert text in r.json()["detail"]["message"], r.text


GOOD = [
    ("Line", {"x": -0.1}),
    ("Line", {"num_parallel": 2}),
    ("Line", {"type": ""}),
    ("Line", {"type": "Al/St 240/40 4-bundle 380.0"}),
    ("Transformer", {"tap_side": 1}),
    ("Transformer", {"tap_position": 3}),
    ("Bus", {"v_mag_pu_max": float("inf")}),
]


@pytest.mark.parametrize("cls, attrs", GOOD)
def test_a_good_engine_input_passes(cls, attrs):
    assert R.check(cls, attrs, {"x": 0.1}) is None


def test_a_legacy_row_holding_a_bad_value_still_loads_and_other_edits_pass():
    stored = {"x": 0.0, "num_parallel": 0.5}
    assert R.check("Line", {"s_nom": 120.0}, stored) is None
    assert R.check("Line", {"x": 0.0}, stored) is None  # re-sending the stored value


def test_the_new_inputs_change_the_network_fingerprint():
    from tests.test_energization_per_period import _fp_ctx

    from services.workflow_tools import _network_input_fingerprint

    def fp(**kw):
        n = pypsa.Network()
        n.add("Bus", "B1", v_nom=110)
        n.add("Bus", "B2", v_nom=110)
        n.add("Line", "L1", bus0="B1", bus1="B2", s_nom=100, **({"x": 0.1} | kw))
        return _network_input_fingerprint(_fp_ctx(n))

    base = fp()
    for kw in (
        {"x": 0.2},
        {"r": 0.5},
        {"b": 0.1},
        {"g": 0.1},
        {"num_parallel": 2},
        {"s_max_pu": 0.8},
    ):
        assert fp(**kw) != base, kw


def test_the_bus_voltage_band_changes_the_network_fingerprint():
    from tests.test_energization_per_period import _fp_ctx

    from services.workflow_tools import _network_input_fingerprint

    def fp(**kw):
        n = pypsa.Network()
        n.add("Bus", "B1", v_nom=110, **kw)
        return _network_input_fingerprint(_fp_ctx(n))

    base = fp()
    for kw in ({"v_mag_pu_set": 1.02}, {"v_mag_pu_min": 0.9}, {"v_mag_pu_max": 1.1}):
        assert fp(**kw) != base, kw


@pytest.mark.parametrize(
    "path", ["chat update", "chat bulk", "rest bulk", "rest bulk rows", "preview bulk"]
)
def test_an_unknown_transformer_type_is_dropped_the_same_way_on_every_path(
    client, world, path
):
    """A GUI preset label is no PyPSA type: the single edit drops it; the bulk drops it too, never stores it."""
    call = _call(
        client, path, "Transformer", "T1", "transformers", {"type": "380/220 kV"}
    )
    call()
    assert PyPSAService.get_network().transformers.at["T1", "type"] == ""


def test_a_custom_line_type_of_the_edited_network_is_accepted(client, world):
    n = PyPSAService.get_network()
    n.line_types.loc["Studio 132"] = n.line_types.iloc[0]
    r = client.put(
        "/api/network/lines/L1",
        json={"name": "L1", "bus0": "B1", "bus1": "B2", "type": "Studio 132"},
    )
    assert r.status_code == 200, r.text


def test_a_stored_unknown_line_type_resent_by_a_form_save_is_no_change(client, world):
    n = PyPSAService.get_network()
    n.lines.at["L1", "type"] = "legacy cable"
    r = client.put(
        "/api/network/lines/L1",
        json={
            "name": "L1",
            "bus0": "B1",
            "bus1": "B2",
            "type": "legacy cable",
            "s_nom": 120,
        },
    )
    assert r.status_code == 200, r.text
    assert PyPSAService.get_network().lines.at["L1", "s_nom"] == 120
    assert R.check("Line", {"type": "legacy cable"}, {"type": "legacy cable"}) is None


def test_a_missing_line_type_and_a_nan_are_no_type():
    assert R.problem("Line", "type", None) is None
    assert R.problem("Line", "type", float("nan")) is None


def test_a_nan_or_infinite_reactance_is_left_to_the_finite_check():
    assert "must be a number" in R.problem("Line", "x", float("nan"))
    assert "finite" in R.problem("Line", "x", float("inf"))


@pytest.mark.parametrize("path", ["chat bulk", "rest bulk", "rest bulk rows"])
def test_a_known_type_survives_a_bulk_write(client, world, path):
    for cls, name, collection, label in (
        ("Line", "L1", "lines", "Al/St 240/40 4-bundle 380.0"),
        ("Transformer", "T1", "transformers", "25 MVA 110/20 kV"),
    ):
        _call(client, path, cls, name, collection, {"type": label})()
        assert getattr(PyPSAService.get_network(), collection).at[name, "type"] == label
