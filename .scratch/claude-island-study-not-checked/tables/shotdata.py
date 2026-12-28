# ruff: noqa
# Data for frontend/scripts/island-not-checked-shots.mjs. Run from pypsa-gui/backend; argv: out json. Then add count and keep the ride_, fuel_, grid_former rows.
import sys, json, copy, tempfile, pathlib, logging

sys.path.insert(0, ".")
logging.disable(50)
from tests.test_grid_readiness import _project, PROFILE
from tests.test_island_not_checked import _with
from services.adequacy import grid_readiness as G
from services.adequacy.island_config import validate
from services import campus_island_report as R
from services.solver import island as I

tmp = pathlib.Path(tempfile.mkdtemp())
out = {}


def card(d, n):
    c = G.grid_readiness(d, n, PROFILE)
    return c


d, n = _project(tmp, "eh_datacenter")
for t in ("generators", "storage_units", "links"):
    getattr(n, t)["p_nom_extendable"] = False
n.stores["e_nom_extendable"] = False
isl = validate(json.loads((d / "island_config.json").read_text()))
isl["f_hz"] = 50.0
st = json.loads(json.dumps(I.island_study(n, isl), default=str))
(d / "campus_electrical").mkdir()
(d / "campus_electrical" / "island_study.json").write_text(json.dumps(st))
out["fixed"] = card(d, n)
d2, n2 = _project(tmp, "eh_datacenter_staged")
out["staged"] = card(d2, n2)
out["message"] = str(
    I.IslandMultiPeriodRefusal([int(y) for y in n2.investment_periods])
)
out["config"] = json.loads((d2 / "island_config.json").read_text())


def rep(study):
    study.setdefault("model", "hub LP, plain LOPF (HiGHS) with the island rows")
    return {"caveat": "", "missing": [], "tables": [R._costs(study), R._binding(study)]}


out["tile"] = rep(copy.deepcopy(st))
t = copy.deepcopy(st)
t["scenarios"] = ["ups_bridged", "seamless"]
t["variants"]["seamless"] = {
    "status": "refused",
    "objective": None,
    "reason": "Island-n1-up-bess_new: short by 2.5 with nothing this solve can size",
}
out["table"] = rep(t)
json.dump(out, open(sys.argv[1], "w"), default=str)
