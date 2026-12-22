# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
"""PSS/E (60 Hz) and DGS import -> what the campus drafter makes of it."""

from common import *
from t1_roundtrip import base
from gridspine.handoff.raw_writer import write_raw
from gridspine.ingest.psse_import import read_psse
from gridspine.producers.campus import draft_campus

n = base(60.0)
n.line.loc[1, "in_service"] = False
pp.create_shunt(n, 2, q_mvar=-10, p_mw=0, name="CAP")
from gridspine.handoff.dgs_writer import write_dgs
from gridspine.ingest.dgs_import import read_dgs

p = OUT / "t2.raw"
write_raw(n, p, f_hz=60.0)
r = read_psse([p], {})
q = OUT / "t2.dgs"
write_dgs(n, q)
rd = read_dgs([q])
for tag, res in (("RAW", r), ("DGS", rd)):
    m = res.network
    print(
        "==",
        tag,
        "meta",
        dict(m.meta),
        "sidecars",
        {
            k: (v.get("base_frequency_hz") if isinstance(v, dict) else None)
            for k, v in res.sidecars.items()
        },
    )
    print(
        "report text mentions 60/frequency:",
        [
            x
            for x in res.report.warnings
            + [str(u) for u in res.report.unmapped + res.report.assumed]
            if "requenc" in x or "60" in x
        ],
    )
    try:
        draft_campus(m)
    except Exception as e:
        print("draft as imported ->", type(e).__name__, str(e)[:160])
    m.buses["eh_poc"] = False
    m.buses.loc["HV", "eh_poc"] = True
    try:
        draft_campus(m)
    except Exception as e:
        print("draft with PCC ->", type(e).__name__, str(e)[:160])
    slack = m.generators.index[m.generators.control == "Slack"]
    m.generators["carrier"] = "solar"
    m.generators.loc[slack, "carrier"] = "grid"
    d = draft_campus(m)
    c = d.spec["campus"]
    print(
        "draft: f_hz",
        c["f_hz"],
        "transformers",
        c["transformers"],
        "\n cables",
        {
            k: (
                v["pypsa_name"],
                round(v["c_nf_per_km"]["value"] * v["length_km"]["value"], 3),
            )
            for k, v in c["cables"].items()
        },
        "\n units",
        list(c["units"]),
        "\n skipped",
        d.skipped,
    )
    print(
        "inactive lines",
        list(m.lines.index[~m.lines.active]),
        "net has transformers",
        list(m.transformers.index),
        "shunts",
        len(m.shunt_impedances),
    )
    from gridspine.ingest.campus import build_campus

    try:
        cc = build_campus(d.spec)
        print("build ok trafos", len(cc.net.trafo))
    except Exception as e:
        print("build_campus ->", type(e).__name__, str(e)[:200])
print(
    "source line C nF:",
    (n.line.c_nf_per_km * n.line.length_km * n.line.parallel).tolist(),
)
