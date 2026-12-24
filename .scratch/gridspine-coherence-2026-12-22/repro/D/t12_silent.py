# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
"""DC template + a second path (Transformer, inactive Line, shunt, Store): does the campus draft say it left them out?"""

from common import *
from project_templates import eh_templates as T
from gridspine.schema.island import validate_island_config
from gridspine.producers.campus import draft_campus
from gridspine.ingest.campus import build_campus

n = T.build_eh_datacenter()
for c in ("generators", "storage_units", "links"):
    d = getattr(n, c)
    d.loc[d.p_nom_extendable, "p_nom_opt"] = 20.0
print(n.links[["bus0", "bus1"]].to_string())
print(n.buses[["v_nom", "carrier"]].to_string())
n.add("Transformer", "T_PAR", bus0="grid", bus1="dc_mv", s_nom=63, x=0.12, r=0.004)
n.add("ShuntImpedance", "CAPX", bus="dc_mv", b=12 / 33**2)
n.add("Load", "OFF", bus="dc_mv", p_set=5.0, active=False)
n.add("Bus", "MV9", v_nom=33.0, carrier="AC")
n.add("Line", "LIVE", bus0="dc_mv", bus1="MV9", r=0.1, x=0.1, s_nom=20, length=1.0)
n.add(
    "Line",
    "SPARE",
    bus0="dc_mv",
    bus1="MV9",
    r=0.1,
    x=0.1,
    s_nom=20,
    length=1.0,
    active=False,
)
r = draft_campus(
    n, island=validate_island_config(T.ISLAND_CONFIG["eh_datacenter"]), f_hz=50
)
c = r.spec["campus"]
txt = str(r.skipped) + str([getattr(r, k) for k in vars(r) if k != "spec"])
for k in ("T_PAR", "CAPX", "OFF", "SPARE"):
    print(k, "in campus:", k in str(c), "| named in skipped/notes:", k in txt)
campus = build_campus(r.spec)
print(
    "built; trafos",
    campus.net.trafo.name.tolist(),
    "lines",
    campus.net.line[["name", "in_service"]].values.tolist(),
    "loads",
    campus.net.load[["name", "p_mw", "in_service"]].values.tolist(),
    "shunts",
    len(campus.net.shunt),
)
