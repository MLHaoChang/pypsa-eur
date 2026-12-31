"""SITE-EXAMPLE-1: the example site a new template project starts with.

One table: place, plot size and the bus places in metres from the plot's centre.
``apply`` writes it into a project that was just made from a template: the bus
coordinates, the site anchor (source ``example``, which only this module
writes) and one site. The anchor file also keeps a top-level ``example`` record
of what was written, so that ``move`` can take the untouched parts along when
the user sets their own location. Nothing here derives a time zone or an
ambient temperature, and no component value changes.
"""

from __future__ import annotations

import json
import logging
import math
import os
import pathlib
import shutil

from services.atomic_io import atomic_write_text

logger = logging.getLogger(__name__)

M_PER_DEG = 111_320.0
EXAMPLE_SITE_ID = "example-site"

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


def _offset(lng: float, lat: float, east: float, north: float) -> list[float]:
    x = lng + east / (M_PER_DEG * math.cos(math.radians(lat)))
    if not -180 <= x <= 180:
        x = (x + 180) % 360 - 180
    return [
        round(x, 7),
        round(lat + north / M_PER_DEG, 7),
    ]


def _metres(lng: float, lat: float, origin: list[float]) -> tuple[float, float]:
    return (
        (lng - origin[0]) * M_PER_DEG * math.cos(math.radians(origin[1])),
        (lat - origin[1]) * M_PER_DEG,
    )


def _number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _point(v) -> bool:
    return isinstance(v, list) and len(v) == 2 and all(map(_number, v))


def checked(rec) -> dict | None:
    """The record as ``record`` writes it, or None. It is read back from the
    project's files, which an imported project brings with it."""
    try:
        site = rec["site"]
        buses = rec["buses"]
        boundary = site["boundary"]
        ok = (
            rec["template"] in SITES
            and _point(rec["centre"])
            and abs(rec["centre"][1]) < 90
            and isinstance(buses, dict)
            and len(buses) <= 100
            and all(map(_point, buses.values()))
            and site["id"] == EXAMPLE_SITE_ID
            and isinstance(site["name"], str)
            and isinstance(boundary, list)
            and 3 <= len(boundary) <= 100
            and all(map(_point, boundary))
            and _point([site["origin"]["lng"], site["origin"]["lat"]])
        )
    except (KeyError, TypeError):
        return None
    return rec if ok else None


def record(template_id: str) -> dict | None:
    """What a new project of this template is given, or None."""
    if template_id not in SITES:
        return None
    (place, lat, lng), (width, depth), buses = SITES[template_id]
    w, h = width / 2, depth / 2
    boundary = [
        _offset(lng, lat, e, n) for e, n in ((-w, -h), (w, -h), (w, h), (-w, h))
    ]
    site_away = {}
    if template_id in AWAY:
        # `boundary`: the mark holds only while the plot is still this one.
        site_away["away"] = {
            "units": [f"Generator:{n}" for n in AWAY[template_id]],
            "boundary": [list(v) for v in boundary],
        }
    return {
        "template": template_id,
        "place": place,
        "centre": [lng, lat],
        "buses": {b: _offset(lng, lat, e, n) for b, (e, n) in buses.items()},
        "site": {
            "id": EXAMPLE_SITE_ID,
            "name": "Site 1",
            "buses": list(buses),
            "boundary": boundary,
            "origin": {"lng": lng, "lat": lat},
            "placements": {},
            **site_away,
        },
    }


def apply(project_dir: pathlib.Path, template_id: str) -> bool:
    """Write the example into a just-made project. A failure leaves the project
    as the template made it."""
    rec = record(template_id)
    if rec is None:
        return False
    import pypsa

    from services import site_service
    from services.pypsa_service import PyPSAService
    from services.site_scene import anchor

    nc = project_dir / "network.nc"
    tmp = project_dir / "network.nc.example"
    written = (project_dir / anchor.ANCHOR_FILE, project_dir / "sites.json")
    try:
        with PyPSAService.get_netcdf_io_lock():
            n = pypsa.Network(str(nc))
            names = [b for b in rec["buses"] if b in n.buses.index]
            if len(names) != len(n.buses):
                raise ValueError(
                    f"the example site does not name every bus of {template_id}"
                )
            for b in names:
                n.buses.loc[b, ["x", "y"]] = rec["buses"][b]
            n.export_to_netcdf(str(tmp))
        site_service.write_sites(
            project_dir,
            {"version": site_service.SCHEMA_VERSION, "sites": [rec["site"]]},
        )
        lng, lat = rec["centre"]
        atomic_write_text(
            written[0],
            json.dumps(
                {
                    "version": anchor.SCHEMA_VERSION,
                    "revision": 1,
                    "anchor": {
                        "lat": lat,
                        "lng": lng,
                        "source": anchor.EXAMPLE,
                        "confirmed": True,
                    },
                    "example": rec,
                },
                sort_keys=True,
            ),
        )
        os.replace(tmp, nc)
    except Exception:  # noqa: BLE001 - a project without an example site is still a project
        logger.exception("writing the example site of %s failed", template_id)
        for path in (tmp, *written):
            path.unlink(missing_ok=True)
        return False
    return True


def move(
    project_name: str, project_dir: pathlib.Path, lat: float, lng: float, step
) -> dict | None:
    """After the user confirmed (lat, lng): move what is still exactly where the
    example put it, by the same metres. None when there is nothing to say;
    ``{"state": "not_loaded"}`` when the project is not the open one.

    A bus is found by its place, so a renamed one moves too. The record stays
    after a move (``moved``), since an undo, or closing without saving, puts the
    buses back where the example put them. The site is moved with the first
    move; confirming the example's own place ends the record.

    ``step`` is the caller's undo step. The network lock is taken before the
    scene lock, as `put_sites` does."""
    from services import dirty_state, site_service
    from services.pypsa_service import PyPSAService
    from services.site_scene import anchor
    from services.site_scene.store import enabled_site_ids, project_lock

    stored = anchor.read_anchor(project_dir).get("example")
    if stored is None:
        return None
    rec = checked(stored)
    if rec is None:
        logger.warning("the example record of %s is not one we wrote", project_name)
        return None
    old = rec["centre"]
    again = rec.get("moved") is True

    def target(p: list[float]) -> list[float]:
        return _offset(lng, lat, *_metres(p[0], p[1], old))

    def same(a, b) -> bool:
        return math.isclose(a[0], b[0], abs_tol=1e-9) and math.isclose(
            a[1], b[1], abs_tol=1e-9
        )

    kept_here = same([lng, lat], old)
    out: dict = {"state": "done", "moved": [], "stayed": [], "site": "none"}
    with PyPSAService.get_lock():
        ctx = PyPSAService.get_active_context()
        if ctx.loaded_project != project_name or ctx.network is None:
            return {"state": "not_loaded"}
        buses = ctx.network.buses
        todo = {}
        for name in [] if kept_here else list(buses.index):
            here = [float(buses.x[name]), float(buses.y[name])]
            for was in rec["buses"].values():
                if same(here, was):
                    todo[name] = target(was)
                    break
        if not (again or kept_here):
            out["stayed"] = [
                name
                for name, was in rec["buses"].items()
                if name in buses.index
                and name not in todo
                and not same([float(buses.x[name]), float(buses.y[name])], target(was))
            ]
        if todo:
            step.take()
            for name, to in todo.items():
                ctx.network.buses.loc[name, ["x", "y"]] = to
            dirty_state.bump_inputs(ctx)
            dirty_state.bump_revision(ctx)
            dirty_state.mark_dirty(ctx)
            out["moved"] = list(todo)

        with project_lock(project_dir):
            made = rec["site"]
            doc = site_service.read_sites(project_dir)
            site = next((s for s in doc["sites"] if s.get("id") == made["id"]), None)
            if site is not None and not kept_here:
                out["site_name"] = site.get("name", made["name"])
                boundary = [target(v) for v in made["boundary"]]
                if (
                    again
                    or made["id"] in enabled_site_ids(project_dir)
                    or site.get("boundary") != made["boundary"]
                ):
                    out["site"] = (
                        "moved" if site.get("boundary") == boundary else "stays"
                    )
                    if again and out["site"] == "moved":
                        out["site"] = "none"
                else:
                    folder = site_service.site_dir(project_dir, made["id"])
                    site["boundary"] = boundary
                    if (
                        isinstance(site.get("away"), dict)
                        and site["away"].get("boundary") == made["boundary"]
                    ):
                        site["away"]["boundary"] = [list(v) for v in boundary]
                    if site.get("origin") == made["origin"]:
                        o = target([made["origin"]["lng"], made["origin"]["lat"]])
                        site["origin"] = {"lng": o[0], "lat": o[1]}
                    site.pop("context_fetched_at", None)
                    site_service.write_sites(project_dir, doc)
                    # Fetched map context belongs to the old place.
                    shutil.rmtree(folder, ignore_errors=True)
                    out["site"] = "moved"
            current = anchor.read_anchor(project_dir)
            if kept_here:
                current.pop("example", None)
            else:
                current["example"] = {**rec, "moved": True}
            atomic_write_text(
                project_dir / anchor.ANCHOR_FILE, json.dumps(current, sort_keys=True)
            )
    if again and not out["moved"]:
        return None
    return out
