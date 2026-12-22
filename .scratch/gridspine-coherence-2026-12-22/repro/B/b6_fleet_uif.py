# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
"""B6: UIF / restart source / E4 N+1 of a 30 MW genset fleet: one row with unit_mw 10 vs three 10 MW rows. Also pf_rated effect on campus base."""

import warnings, logging, copy

warnings.filterwarnings("ignore")
logging.disable(50)
import sys

sys.path.insert(0, "/home/user/pypsa-eur/pypsa-gui/backend")
import json, pathlib, project_templates.eh_templates as T
from gridspine.schema.island import validate_island_config
from gridspine.producers.campus import draft_campus
from gridspine.ingest.campus import build_campus
from gridspine.static.ssti_uif import campus_uif
from gridspine.drivers import campus_study as cs

cfg = json.loads(
    pathlib.Path(
        "/home/user/pypsa-eur/pypsa-gui/backend/project_templates/eh_datacenter/island_config.json"
    ).read_text()
)


def spec(fleet):
    n = T.BUILDERS["eh_datacenter"]()
    c = copy.deepcopy(cfg)
    n.storage_units.loc["bess_new", ["p_nom", "p_nom_extendable"]] = [40.0, False]
    n.generators.loc["genset_new", ["p_nom", "p_nom_extendable"]] = [
        30.0 if fleet else 10.0,
        False,
    ]
    if not fleet:
        for i in ("b", "c"):
            n.add(
                "Generator", "genset_new_" + i, bus="dc_mv", carrier="gas", p_nom=10.0
            )
            c["units"]["genset_new_" + i] = copy.deepcopy(c["units"]["genset_new"])
    return draft_campus(n, validate_island_config(c)).spec


for fleet in (True, False):
    s = spec(fleet)
    k = build_campus(s)
    u = campus_uif(k, 0.1)
    r = u.rows
    print("fleet row, unit_mw 10" if fleet else "three 10 MW rows")
    print("  restart source:", cs._island_source(k)[1])
    m = [x for x in r["unit"].unique()] if "unit" in r else r.columns.tolist()
    col = "machine" if "machine" in r else "unit"
    print(
        r[(r.role != "pcc") & r[col].str.contains("NEW")]
        .groupby([col, "bus", "case"])
        .uif.max()
        .round(3)
        .to_string()
    )
