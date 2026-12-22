# ruff: noqa: E402, E731, F403, F405, F811, F841
import copy
import logging
import tempfile
import warnings

warnings.filterwarnings("ignore")
from pathlib import Path

from tests.gridspine.test_dgs_import import HEAD, ROWS, dgs_text, read_text

logging.disable(50)
d = Path(tempfile.mkdtemp())


def go(label, edit, show, keys=()):
    h, r = copy.deepcopy(HEAD), copy.deepcopy(ROWS)
    edit(h, r)
    try:
        res = read_text(d, dgs_text(r, h))
    except Exception as e:
        print("==", label, "REFUSED", e)
        return
    rep = res.report
    txt = [str(x) for x in rep.unmapped + rep.assumed] + rep.warnings
    print(
        "==",
        label,
        "\n  ->",
        show(res.network),
        "\n   report mentions",
        {k: [t[:160] for t in txt if k.lower() in t.lower()] for k in keys},
    )


def col(cls, name, vals):
    def f(h, r):
        h[cls] += ";" + name
        vs = vals if isinstance(vals, list) else [vals] * len(r[cls])
        r[cls] = [a + ";" + str(v) for a, v in zip(r[cls], vs)]

    return f


nop = lambda h, r: None
go(
    "base",
    nop,
    lambda n: (
        n.generators[["p_nom", "p_set", "q_set", "control", "active"]].to_string(),
        n.buses.index.tolist(),
        n.lines[["s_nom", "bus0", "bus1", "active"]].to_string(),
        n.transformers[["s_nom", "tap_ratio", "phase_shift"]].to_string(),
    ),
)
go(
    "ElmGenstat ngnum=4",
    col("ElmGenstat", "ngnum(i)", 4),
    lambda n: n.generators.loc["PV", ["p_nom", "p_set", "q_set"]].to_dict(),
    ["ngnum", "parallel"],
)
go(
    "ElmSym ngnum=3",
    col("ElmSym", "ngnum(i)", 3),
    lambda n: n.generators.loc["Gen", ["p_nom", "p_set"]].to_dict(),
    ["ngnum", "parallel"],
)


def cq(h, r):
    col("ElmSym", "av_mode(a:10)", "constq")(h, r)
    col("ElmSym", "qgini(r)", 1.5)(h, r)


go(
    "ElmSym constq",
    cq,
    lambda n: n.generators.loc["Gen", ["control", "p_set", "q_set"]].to_dict(),
    ["constq", "av_mode", "reactive", "qgini"],
)
go(
    "ElmSym motor",
    col("ElmSym", "i_mot(i)", 1),
    lambda n: n.generators.loc["Gen", ["control", "p_set"]].to_dict(),
    ["motor"],
)
go(
    "ElmTr2 ratfac 1.4",
    col("ElmTr2", "ratfac(r)", 1.4),
    lambda n: n.transformers.loc["T2W", "s_nom"],
    ["ratfac", "rating factor"],
)
go(
    "ElmLne fline .5",
    col("ElmLne", "fline(r)", 0.5),
    lambda n: n.lines.loc["L1", "s_nom"],
    ["fline", "derat"],
)
go(
    "TypTr2 phitr 90 (quadrature booster), nntap -2",
    col("TypTr2", "phitr(r)", 90),
    lambda n: n.transformers.loc["T2W", ["tap_ratio", "phase_shift"]].to_dict(),
    ["phitr", "tap"],
)
go(
    "ElmTerm outserv: LV",
    lambda h, r: r["ElmTerm"].__setitem__(2, "12;LV;2;11.0;1"),
    lambda n: (
        n.loads.active.to_dict(),
        n.generators.active.to_dict(),
        n.transformers.active.to_dict(),
        n.buses.columns.intersection(["active"]).tolist(),
    ),
    ["out of service", "outserv"],
)


def cs(h, r):
    r["StaSwitch"].append("91;S-C1;100;0")


go(
    "closed coupler C1 whose own cubicle switch is OPEN",
    cs,
    lambda n: n.buses.index.tolist(),
    ["C1", "S-C1", "coupler"],
)
go(
    "closed coupler, outserv=1",
    col("ElmCoup", "outserv(i)", 1),
    lambda n: n.buses.index.tolist(),
    ["C1"],
)


def t3(h, r):
    r["StaSwitch"].append("92;S-T3-LV;110;0")


go(
    "T3W with only LV-side switch open",
    t3,
    lambda n: n.transformers.index.tolist(),
    ["T3W"],
)
