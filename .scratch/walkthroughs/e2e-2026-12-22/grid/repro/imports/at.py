import pathlib
import tempfile

from gridspine.ingest.psse_import import read_psse

# the repo's own PSS/E v35 case, plus the @! header lines PSS/E 35 itself writes
src = (
    pathlib.Path("/home/user/pypsa-eur/tests/gridspine/data/campus_bundle_psse_v35.raw")
    .read_text()
    .splitlines()
)


def t(l, lab):
    p = pathlib.Path(tempfile.mkdtemp()) / "a.raw"
    p.write_text("\n".join(l))
    try:
        print(lab, read_psse([p], {}).report.counts)
    except Exception as e:
        print(lab, "REFUSED", e)


t(src, "as is")
i = next(k for k, l in enumerate(src) if "BEGIN BUS" in l)
t(
    src[: i + 1]
    + ["@!   I,'NAME        ', BASKV, IDE,AREA,ZONE,OWNER, VM,        VA"]
    + src[i + 1 :],
    "@! before buses",
)
t(["@!IC,SBASE,REV,XFRRAT,NXFRAT,BASFRQ"] + src, "@! line 1")
