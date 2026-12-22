# ruff: noqa: E402, E731, F403, F405, F811, F841
import logging
import warnings

warnings.filterwarnings("ignore")
logging.disable(50)
import tempfile
from pathlib import Path

from gridspine.ingest.psse_import import read_psse

d = Path(tempfile.mkdtemp())


def go(txt, label):
    p = d / "a.raw"
    p.write_text(txt)
    print("==", label)
    try:
        r = read_psse([p], {})
    except Exception as e:
        print("REFUSED", type(e).__name__, e)
        return
    print(
        r.report.counts,
        "\n unm",
        [
            (u.source_item if hasattr(u, "source_item") else u)
            for u in r.report.unmapped
        ],
        "\n ass",
        [(a) for a in r.report.assumed if "cost" not in str(a)],
        "\n warn",
        r.report.warnings,
    )
    return r.network


def v33(
    tr2="0.0, 0.1, 100",
    br="1,2,'1',0.01,0.1,0,100",
    gen="1,'1',50,0,99,-99,1.0,0,100,0,1,0,0,1,1,100,200,0",
):
    return "\n".join(
        [
            "0,100,33,0,1,60",
            "t",
            "t",
            "1,'A',230,3",
            "2,'B',230,1",
            "3,'C',115,1",
            "0",
            "2,'1',1,1,1,50,10",
            "0",
            "0",
            gen,
            "0",
            br,
            "0",
            "2,3,0,'1',1,1,1,0,0,2,'T',1",
            tr2,
            "1.0,0,0,100",
            "1.0,0",
            "0",
        ]
        + ["0"] * 11
        + ["Q"]
    )


go(v33(), "base")
go(v33(tr2="0, 0.1, 100"), "R1-2 written as 0")


def v35(at=False, dg="", term=""):
    h = lambda s: ["@!" + s] if at else []
    return "\n".join(
        [
            *h("IC,SBASE,REV,XFRRAT,NXFRAT,BASFRQ"),
            "0,100,35,0,1,60",
            "t",
            "t",
            "GENERAL, THRSHZ=0.0001",
            "0 / END OF SYSTEM-WIDE DATA, BEGIN BUS DATA",
            *h("   I,'NAME        ', BASKV, IDE"),
            "1,'A',230,3",
            "2,'B',230,1",
            "0 / END OF BUS DATA, BEGIN LOAD DATA",
            *h("I,'ID',STAT"),
            "2,'1',1,1,1,50,10,0,0,0,0,1,1,0" + dg,
            "0",
            "0",
            "1,'1',50,0,99,-99,1.0,0,0,100,0,1,0,0,1,1,100,200,0,0",
            "0",
            "1,2,'1',0.01,0.1,0,'L',100",
            "0",
        ]
        + ["0"] * 16
        + ["Q"]
    )


go(v35(), "v35 base")
n = go(v35(dg=",30,5,1,''"), "v35 DGENP=30 DGENQ=5 DGENM=1")
print(
    n.loads[["p_set", "q_set"]] if n is not None else "",
    [c for c in n.loads if "gen" in c.lower()],
)
go(v35(at=True), "v35 with @! header lines")
