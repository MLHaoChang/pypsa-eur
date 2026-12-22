# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: CC0-1.0
"""E6-01: the readiness row compares what the site's inverters can supply; the code's band is about what the site draws."""
import logging, math, pathlib, tempfile, warnings
warnings.filterwarnings("ignore"); logging.disable(logging.WARNING)
from tests.test_grid_readiness import _project
from services.adequacy.grid_readiness import grid_readiness
from gridspine.static.campus_reactive import requirement_from
import yaml
import gridspine
CODES = yaml.safe_load((pathlib.Path(gridspine.__file__).parent / 'templates/data/grid_codes.yaml').read_text())
PROFILE = CODES.get('profiles', CODES)['eu_rfg_dcc_ce']
for size in (1.0, 200.0):                      # MW of each battery
    for pf in (0.97, 0.80):                    # the site's own power factor at the connection capacity
        d, n = _project(pathlib.Path(tempfile.mkdtemp()), "eh_datacenter", {})
        su = n.storage_units
        su["p_nom_extendable"] = False; su["p_nom"] = size
        n.loads["power_factor"] = pf
        r = {x["id"]: x for x in grid_readiness(d, n, "eu_rfg_dcc_ce")["rows"]}["reactive_range"]
        lim = requirement_from(PROFILE, 40.0).__dict__
        band = next(v for k, v in lim.items() if isinstance(v, float) and v != 40.0)
        q = 40.0 * math.tan(math.acos(pf))
        print(f"batteries {size:g} MW, site pf {pf}: readiness {r['project_value']} >= {r['limit']} Mvar -> {r['verdict']} ({r['note']}) | "
              f"site draws {q:.2f} Mvar, band +-{band:.2f} -> {'inside' if q <= band else 'OUTSIDE'} before correction")
