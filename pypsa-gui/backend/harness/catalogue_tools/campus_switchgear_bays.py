"""
The rated current and price of a switchgear bay (BAY-RATING-1): schemas and routes.

Dispatchers: `services/chat_dispatchers/campus_switchgear_bays.py`; service:
`services/campus_bay_ratings.py`; edit card: `harness/edit_card_campus.py`.
"""

from __future__ import annotations

from harness.catalogue_base import _t

ORDER = 2026122301

TOOLS = [
    _t(
        "campus_get_switchgear_bays",
        "The rated current and price of one switchgear bay per voltage level of a capacity-expansion (hub) "
        "project's campus: {levels (vn_kv, i_rated_a in amperes, source assumed|datasheet|measured|declared, "
        "differs: the library's entries of this voltage do not agree, so i_rated_a is null; prices: one per "
        "short-circuit rating (id, ik_rated_ka, price_eur per bay, source, still_library: higher|lower when the "
        "rated current was changed that way and this price is still the shipped one)), "
        "not_priced_kv (campus voltages the library has no switchgear for, so their bays have no price), price_year and currency (of the money, in which price_eur is given whatever its name says)}. "
        "A feeder that carries more than one bay's rated current gets more bays. "
        "409 for a project of another kind. Safety: read.",
        {"project_id": {"type": "string"}},
        ["project_id"],
    ),
    _t(
        "campus_set_switchgear_bays",
        "Set the rated current per switchgear bay, in amperes (100 to 10000, levels), for one or more voltage "
        "levels, and the price per bay in the library's currency (1000 to 10000000, prices), for one or more of the library's "
        "switchgear entries by id from campus_get_switchgear_bays. For a hub project's campus. Only what you give "
        "changes; it is kept in the project's own copy of the asset library with the source declared. The price "
        "does not follow the rated current: a bay with a higher one costs more, so say when a price is still the "
        "library's and ask the user for theirs; never make one up. The number of bays, the "
        "equipment schedule and the investment change with the next campus run (campus_run_study); results of an "
        "earlier run turn stale. 422 names a voltage without switchgear, an unknown entry or a value outside the range, and "
        "nothing is saved. Returns the same as campus_get_switchgear_bays. Safety: write.",
        {
            "project_id": {"type": "string"},
            "levels": {
                "type": "array",
                "minItems": 1,
                "maxItems": 50,
                "items": {
                    "type": "object",
                    "properties": {
                        "vn_kv": {"type": "number"},
                        "i_rated_a": {"type": "number"},
                    },
                    "required": ["vn_kv", "i_rated_a"],
                    "additionalProperties": False,
                },
            },
            "prices": {
                "type": "array",
                "minItems": 1,
                "maxItems": 200,
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "price_eur": {"type": "number"},
                    },
                    "required": ["id", "price_eur"],
                    "additionalProperties": False,
                },
            },
        },
        ["project_id"],
    ),
]

ROUTES = {
    "campus_get_switchgear_bays": [
        ("GET", "/api/campus-electrical/{name}/switchgear-bays")
    ],
    "campus_set_switchgear_bays": [
        ("PUT", "/api/campus-electrical/{name}/switchgear-bays")
    ],
}

EFFECTS = {"campus_set_switchgear_bays": "read_back"}
