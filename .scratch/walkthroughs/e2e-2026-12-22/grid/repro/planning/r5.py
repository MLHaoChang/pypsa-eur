# ruff: noqa: E402, E731, F403, F405, F811, F841
from common import *
from fastapi import FastAPI
from fastapi.testclient import TestClient

from gridspine.drivers.readback import *

run = D / "run2"
lf = pd.read_csv(run / "bundle_h1/lf_bus.csv").rename(columns={"bus": "bus_name"})
lf.loc[3, "vm_pu"] = np.nan
lf.to_csv(D / "x.csv", index=False)
ingest_powerfactory_results(run, 1, D / "x.csv")
app = FastAPI()


@app.get("/f")
def f():
    return result_figure(run, 1, "vm")


print(
    "figure HTTP", TestClient(app, raise_server_exceptions=False).get("/f").status_code
)
try:
    StudyConfig.from_json(
        {
            **StudyConfig(
                outdir="x", from_external="a.csv", from_external_loads="b.csv"
            ).to_json(),
            "from_dispatch": "/r",
            "from_network": None,
        }
    )
except Exception as e:
    print(e)
