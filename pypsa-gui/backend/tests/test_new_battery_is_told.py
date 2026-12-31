"""The assistant's reads say that a new battery does not get the storage class's defaults."""

from services import chat_tools
from services.asset_schema.new_unit_defaults import battery_defaults, electric_carriers


def test_the_assistant_is_told_what_a_new_battery_gets():
    page = chat_tools.get_component_schema("StorageUnit", query="max_hours")
    assert page["battery"]["values"] == battery_defaults()
    assert page["battery"]["carriers"] == electric_carriers()
    assert "battery" in page["battery"]["note"]
    assert "battery" not in chat_tools.get_component_schema("Generator")

    from harness import catalogue

    text = next(
        t["description"] for t in catalogue.TOOLS if t["name"] == "get_asset_reference"
    )
    assert "what it gets instead of defaults" in " ".join(text.split())
