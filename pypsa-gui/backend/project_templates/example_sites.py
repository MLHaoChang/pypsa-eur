"""Where each template's example site is: data only, one entry per template.
``services/example_site.py`` reads it and writes it into new projects."""

from __future__ import annotations

# Each plot was chosen on satellite imagery about 1 km across: open ground, no
# roof, road or plant. The data centre's brownfield has a paved strip across it.
_FRANKFURT = ("Frankfurt-Griesheim", 50.0938, 8.5853)
_BRUNSBUETTEL = ("Brunsbüttel", 53.8938, 9.1742)
_TILOS = ("Tilos", 36.41665, 27.3723)
_CALAMA = ("Calama", -22.33224, -68.87517)
_BRANDENBURG = ("Brandenburg", 52.6305, 13.7656)

# (place, plot (width, depth) in metres, {bus: (metres east, metres north)})
_DATACENTRE = (
    _FRANKFURT,
    (200, 200),
    {"grid": (-40, 35), "dc_mv": (0, 0), "it_bus": (55, -45)},
)
_HYDROGEN = (
    _BRUNSBUETTEL,
    (380, 440),
    {"grid": (-60, 50), "hub": (-10, 0), "h2": (30, -40)},
)
_MICROGRID = (
    _TILOS,
    (300, 300),
    {"mainland": (-75, 65), "island": (0, 0), "hospital": (90, -80)},
)

SITES: dict[str, tuple] = {
    "eh_datacenter": _DATACENTRE,
    "eh_datacenter_staged": _DATACENTRE,
    "eh_h2_hub": _HYDROGEN,
    "eh_h2_hub_staged": _HYDROGEN,
    "eh_ammonia_staged": (
        ("Brunsbüttel", 53.8944, 9.1742),
        (380, 300),
        {"grid": (-55, 55), "hub": (-30, 20), "h2": (25, 5), "nh3": (25, -30)},
    ),
    "eh_microgrid": _MICROGRID,
    "eh_microgrid_staged": _MICROGRID,
    "eh_concentrator_staged": (
        _CALAMA,
        (580, 340),
        {
            "grid": (-70, 65),
            "site": (-30, 30),
            "ore_rom": (-55, -35),
            "ore_fine": (-10, -20),
            "slurry": (10, 5),
            "concentrate": (0, -10),
        },
    ),
    "eh_ipp_hybrid": (_BRANDENBURG, (440, 140), {"grid": (-90, 15), "poi": (0, 0)}),
}

# Templates that start without a site, and why. Every catalogue entry is in one
# of the two (tests/test_example_site.py).
_STAGED = tuple(
    f"{kind}_new_{year}" for year in (2027, 2030, 2035) for kind in ("wind", "solar")
)
_FARMS = ("wind_farm", "solar_park")
_ISLAND = ("pv_plant", "wind_turbines")

# The example's own wind and solar fields that are too large for a plant plot:
# they count as away from it until the user changes the boundary. By name, so
# roof or small solar that belongs on the plot keeps its check. No template
# models a line to any of them.
AWAY: dict[str, tuple[str, ...]] = {
    "eh_h2_hub": _FARMS + ("wind_new", "solar_new"),
    "eh_h2_hub_staged": _FARMS + _STAGED,
    "eh_ammonia_staged": _FARMS + _STAGED,
    "eh_microgrid": _ISLAND,
    "eh_microgrid_staged": _ISLAND
    + tuple(
        f"{kind}_new_{year}" for year in (2027, 2030, 2035) for kind in ("pv", "wind")
    ),
    "eh_concentrator_staged": ("pv_new_2027", "pv_new_2030", "pv_new_2035"),
    "eh_ipp_hybrid": ("wind_farm", "pv_plant"),
}

NO_SITE: dict[str, str] = {
    "eh_site": "the user's own site: the location is asked for",
    "3bus": "a textbook network, not a site",
    "ieee14": "a textbook network, not a site",
    "ieee39": "a textbook network, not a site",
    "belgium": "a country's grid with its own coordinates, not a site",
}
