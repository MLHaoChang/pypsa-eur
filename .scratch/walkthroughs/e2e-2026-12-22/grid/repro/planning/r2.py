# ruff: noqa: E402, E731, F403, F405, F811, F841
import warnings

from common import *

from gridspine.drivers.readback import *
from gridspine.static.capacity import *

warnings.filterwarnings("ignore")
run = D / "run2"
shutil.rmtree(run, ignore_errors=True)
a, b = tables("A", {0: 0.6, 1: 0.8})
run_study(StudyConfig(outdir=run, k=1, from_external=a, from_external_loads=b))
from gridspine.drivers.connection import assess_facility

r = assess_facility(run, {"bus": "BUS_16", "load_mw": 300})
pd.set_option("display.width", 250, "display.max_colwidth", 200)
print(r[r.hour == 0][["check", "status", "value", "limit", "detail"]].to_string())
r = assess_facility(run, {"bus": "BUS_16", "load_mw": 0, "onsite_mw": 200})
print(r[r.hour == 0][["check", "status", "value", "limit", "detail"]].to_string())
lf = pd.read_csv(run / "bundle_h1/lf_bus.csv").rename(columns={"bus": "bus_name"})


def t(name, df=None, raw=None, br=None):
    p = D / "x.csv"
    if raw is not None:
        p.write_bytes(raw)
    else:
        df.to_csv(p, index=False)
    try:
        s = ingest_powerfactory_results(run, 1, p, br)
        print(name, "pass", s["pass"], s["bus"], s["branches"])
        f = result_figure(run, 1, "vm")
        try:
            json.dumps(f, allow_nan=False)
            print("  figure ok")
        except ValueError as e:
            print("  figure JSON:", e)
        try:
            json.dumps(s, allow_nan=False)
            print("  summary ok")
        except ValueError as e:
            print("  summary JSON:", e)
    except Exception as e:
        print(name, type(e).__name__, str(e)[:140])


x = lf.copy()
x.loc[3, "vm_pu"] = np.nan
t("blank", x)
x = lf.copy().astype({"vm_pu": object})
x.loc[3, "vm_pu"] = "----"
t("dashes", x)
t("dup", pd.concat([lf, lf.iloc[:1]]))
t("utf16", raw=lf.to_csv(index=False).encode("utf-16"))
t("empty", raw=b"")
t("decimalcomma", raw=lf.to_csv(index=False, sep=";", decimal=",").encode())
x = lf.copy()
x["va_degree"] += 360
t("wrap", x)
