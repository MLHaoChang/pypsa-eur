# ruff: noqa: E402, E731, F403, F405, F811, F841
import warnings

from common import *

warnings.filterwarnings("ignore")
a, b = tables("A", {0: 0.6, 1: 0.8})
ov = D / "ov.json"
ov.write_text(
    json.dumps(
        {
            "G_BUS_32": {
                "h_s": {"value": 70.0, "source": "measured", "edited_by": "user"},
                "xd_pp": {"value": 0.035, "source": "measured", "edited_by": "user"},
            }
        }
    )
)
from gridspine.templates.unit_params import load_unit_templates

q = load_unit_templates().params.query("unit_id=='G_BUS_32'").set_index("param")
print("shipped", q.loc[["h_s", "xd_pp"]].value.to_dict())
out = {}
for tag, o in (("base", None), ("edit", ov)):
    run = D / ("run6" + tag)
    shutil.rmtree(run, ignore_errors=True)
    run_study(
        StudyConfig(
            outdir=run, k=1, from_external=a, from_external_loads=b, templates_overlay=o
        )
    )
    m = pd.read_csv(run / "metrics.csv").inertia_excl_equiv_mws.tolist()
    dyr = (run / "bundle_h0/case39_h0.dyr").read_text()
    fl = pd.read_csv(run / "bundle_h0/fault_levels.csv")
    out[tag] = (
        m,
        dyr,
        fl.query("bus=='BUS_32' and case=='max'").sk_mva.iloc[0],
        load_unit_templates(overlay=o).units.at["G_BUS_32", "mbase_mva"],
    )
    print(
        tag,
        "inertia",
        m,
        "Sk BUS_32",
        out[tag][2],
        "prov",
        ledger_entries(run)["provenance_counts"],
        "freshness",
    )
    print(
        [
            l
            for l in dyr.splitlines()
            if l.strip().startswith("32 ") or l.startswith("32,")
        ][:2]
    )
    print(
        [
            l
            for l in (run / "bundle_h0/ledger.md").read_text().splitlines()
            if "G_BUS_32" in l and ("h_s" in l or "xd_pp" in l)
        ]
    )
print("dyr identical:", out["base"][1] == out["edit"][1], "mbase", out["edit"][3])
