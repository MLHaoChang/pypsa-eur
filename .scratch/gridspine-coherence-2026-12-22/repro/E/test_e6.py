# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
"""E6: the TRGC pack's GC-08 tables and scorecard rows after the campus run went stale."""

import json, pypsa, yaml
from common import *
from services import campus_electrical_service as ce, project_registry
from services.grid_compliance import ssti_source, sources, tracker, pack
from tests.test_campus_electrical_service import hub, user_and_db


def test_pack(hub):
    from services import grid_code_setting

    grid_code_setting.put(hub, "sagc_assumed")
    ce.draft(hub)
    ce.run(hub, {"k": 1, "invest": False, "profile": "sagc_assumed"})
    t0 = sources.read(hub, "GC-08")
    print("[fresh]", t0[0], [t.caption[:200] for t in t0[1] or []])
    p = project_registry.project_dir(hub) / "network.nc"
    n = pypsa.Network(str(p))
    n.links.loc["grid_import", "p_nom"] = 5.0
    n.loads_t.p *= 0.1
    n.links_t.p0 *= 0.1
    n.export_to_netcdf(str(p))
    spec = yaml.safe_load(ce.get_state(hub)["campus_yaml"])
    spec["campus"]["pcc"]["sk_min_mva"]["value"] = 300.0
    ce.save_campus(hub, yaml.safe_dump(spec))
    print("[edited] campus stale:", ce.get_state(hub)["stale"])
    t1 = sources.read(hub, "GC-08")
    print(
        "[stale]",
        t1[0],
        "identical tables:",
        [t.model_dump() for t in t0[1] or []] == [t.model_dump() for t in t1[1] or []],
    )
    from services.grid_compliance import catalogue as cat

    code = [d.code for d in cat.BY_CODE.values() if "GC-08" in d.packages][0]
    tracker.freeze(hub, code)
    blob, man = pack.build(hub, code, include_pdf=False)
    import zipfile, io, re

    z = zipfile.ZipFile(io.BytesIO(blob))
    print(
        "[pack]",
        code,
        "freeze_state:",
        man["freeze_state"],
        "sources:",
        man["sources"],
        [x for x in z.namelist() if "GC-08" in x],
    )
    doc = z.read([x for x in z.namelist() if x.endswith(".docx")][0])
    xml = zipfile.ZipFile(io.BytesIO(doc)).read("word/document.xml").decode()
    txt = re.sub("<[^>]+>", " ", xml)
    print(
        "[docx] mentions 'out of date':",
        "out of date" in txt.lower(),
        "| 'stale':",
        "stale" in txt.lower(),
        "| 'changed since':",
        "changed since" in txt.lower(),
        "| 'run the study again':",
        "again" in txt.lower(),
    )
