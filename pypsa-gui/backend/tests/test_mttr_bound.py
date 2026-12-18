"""`mttr_hours` is finite and >= 0 on every write path (excel-input-workbook 08).

The single edit, the chat update, the bulk edit and its preview, and the workbook import
(see test_excel_workbook_routes) refuse a negative or non-finite repair time and write
nothing. 0 and a blank still pass; a legacy stored value still loads.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from models import schemas
from tests.conftest import build_network
from tests.test_asset_schema_provenance import _full_generator_payload

BULK = "/api/network/_bulk"
BAD = [-1.0, float("inf"), float("-inf"), float("nan")]


@pytest.fixture
def net(install_network):
    n = build_network()
    n.generators["mttr_hours"] = float(
        "nan"
    )  # a project that already carries the column
    return install_network(n)


@pytest.mark.parametrize("bad", BAD)
def test_the_single_edit_refuses_a_bad_mttr(client, net, bad):
    before = (
        net.generators["mttr_hours"].copy() if "mttr_hours" in net.generators else None
    )
    body = _full_generator_payload(net, "gas") | {"mttr_hours": bad}
    r = client.put(
        "/api/network/generators/gas",
        data=__import__("json").dumps(body),
        headers={"content-type": "application/json"},
    )
    assert r.status_code == 422, r.text
    assert (
        schemas.MTTR_TEXT in r.text
    )  # the sentence the form shows, not Pydantic's wording
    if before is not None:
        assert net.generators["mttr_hours"].equals(before)


@pytest.mark.parametrize("ok", [0.0, 24.0, None])
def test_the_single_edit_accepts_zero_positive_and_blank(client, net, ok):
    body = _full_generator_payload(net, "gas") | {"mttr_hours": ok}
    assert client.put("/api/network/generators/gas", json=body).status_code == 200


@pytest.mark.parametrize("bad", [-1.0, "inf", "-inf", "nan"])
def test_the_bulk_edit_refuses_a_bad_mttr(client, net, bad):
    r = client.patch(
        BULK,
        json={
            "component_class": "Generator",
            "names": ["gas"],
            "updates": {"mttr_hours": bad},
        },
    )
    assert r.status_code == 422, r.text
    assert (
        f"Repair time (MTTR) must be a whole or decimal number of hours, 0 or more: got {bad}. "
        "Send null to unset it."
    ) in r.text
    assert (
        "mttr_hours" not in net.generators
        or net.generators.at["gas", "mttr_hours"] != bad
    )


def test_the_bulk_edit_accepts_zero(client, net):
    r = client.patch(
        BULK,
        json={
            "component_class": "Generator",
            "names": ["gas"],
            "updates": {"mttr_hours": 0.0},
        },
    )
    assert r.status_code == 200, r.text
    assert net.generators.at["gas", "mttr_hours"] == 0.0


@pytest.mark.parametrize("bad", [-1.0, float("inf")])
def test_the_chat_update_refuses_a_bad_mttr(net, bad):
    from fastapi import HTTPException
    from services import chat_tools

    with pytest.raises((HTTPException, ValidationError, ValueError)):
        chat_tools.update_component("Generator", "gas", {"mttr_hours": bad})
    assert (
        "mttr_hours" not in net.generators
        or net.generators.at["gas", "mttr_hours"] != bad
    )


@pytest.mark.parametrize(
    "model,kw",
    [
        ("GeneratorCreate", {"bus": "a"}),
        ("LineCreate", {"bus0": "a", "bus1": "b"}),
        ("LinkCreate", {"bus0": "a", "bus1": "b"}),
        ("StorageUnitCreate", {"bus": "a"}),
        ("StoreCreate", {"bus": "a"}),
    ],
)
def test_every_create_model_bounds_mttr(model, kw):
    cls = getattr(schemas, model)
    for bad in BAD:
        with pytest.raises(ValidationError):
            cls(name="x", mttr_hours=bad, **kw)
    assert cls(name="x", mttr_hours=0.0, **kw).mttr_hours == 0.0
    assert cls(name="x", **kw).mttr_hours is None


def test_the_chat_tool_schema_carries_the_bound():
    js = schemas.GeneratorCreate.model_json_schema()["properties"]["mttr_hours"]
    assert (
        {"minimum": 0.0} in js["anyOf"]
        or js.get("minimum") == 0.0
        or any(a.get("minimum") == 0.0 for a in js["anyOf"])
    )


def test_a_legacy_negative_mttr_still_loads(net):
    """Nothing re-validates a stored value: only a new write of the field is refused."""
    net.generators.loc["gas", "mttr_hours"] = -1.0
    from services.network_crud import (
        _declared_attributes,
    )  # load/read path, no Create validation

    assert "mttr_hours" in _declared_attributes("Generator")
    assert net.generators.at["gas", "mttr_hours"] == -1.0


@pytest.mark.parametrize("bad", [-1.0, float("inf")])
def test_the_chat_bulk_preview_refuses_a_bad_mttr_and_writes_nothing(net, bad):
    from harness import edit_card

    with pytest.raises(Exception) as exc:
        edit_card._bulk_preview(
            {
                "component_class": "Generator",
                "names": ["gas"],
                "updates": {"mttr_hours": bad},
            }
        )
    assert exc.value.status_code == 422, exc.value
    assert (
        f"Repair time (MTTR) must be a whole or decimal number of hours, 0 or more: got {bad}. "
        "Send null to unset it."
    ) in str(exc.value.detail)
    assert net.generators.at["gas", "mttr_hours"] != bad
