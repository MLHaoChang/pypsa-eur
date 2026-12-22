# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E8-29: the firm floor of a mix scenario on a project that was solved before.

  python e8_mix_floor.py     (pypsa-gui/backend and repo root on PYTHONPATH)

Data-centre template with a 10 MW combined-cycle unit in place that may grow.
The base solve built 80 MW. The scenario "scgt_heavy" holds the unit at 10 MW.
"""
import logging
logging.disable(logging.WARNING)
import warnings; warnings.filterwarnings("ignore")
from models.flex_archetypes import DataCentreLoadSpec
from project_templates import eh_templates as T
from services.adequacy import ram_exchange as X
from services.adequacy.rbd import template_rbd
from services.study_chain import mix as M
from tests.test_study_chain_mix import _with_tech

spec = DataCentreLoadSpec.model_validate({**T.dc_load_preset("eh_datacenter"), "ccgt_candidate": True, "scgt_candidate": True, "fuel_cell_candidate": "sofc"})
for target in (0.999, 0.99999):
    for label, opt in (("base solved: 80 MW", 80.0), ("base never solved", None)):
        n = _with_tech(T.build_eh_datacenter(load_spec=spec))
        n.generators.at["ccgt_new", "p_nom"] = 10.0
        if opt is not None:
            n.generators["p_nom_opt"] = n.generators["p_nom"]
            n.links["p_nom_opt"] = n.links["p_nom"]
            n.generators.at["ccgt_new", "p_nom_opt"] = opt
        M.apply_mix(n, M.SCGT_HEAVY)
        g = n.generators.loc["ccgt_new"]
        f = X.firm_floor(template_rbd(n), n.generators.index, target)
        unit = [u["capacity_mw"] for u in f["units"] if u["name"] == "ccgt_new"]
        print(f"RESULT target {target}, {label}: held at {g.p_nom:g} MW (may grow: {bool(g.p_nom_extendable)}), read as {unit}, "
              f"k={f['k']} cover {f['cover_mw']} MW, refused {f['refused']}")
