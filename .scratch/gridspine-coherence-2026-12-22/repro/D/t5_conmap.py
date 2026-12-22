# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
from common import *
import tempfile, glob, shutil, os
from pathlib import Path
from gridspine.ingest import import_result as IR

b = sorted(glob.glob(str(OUT / "dc/*/psse_v35")))[0]
fs = [
    Path(f)
    for f in sorted(glob.glob(b + "/*"))
    if f.rsplit(".", 1)[1] in ("raw", "dyr", "con", "csv")
]
for f in fs:
    try:
        print(f.name, "->", IR.for_file(f).format_id)
    except IR.ImportFormatError as e:
        print(f.name, "->", e)
for pick in (("raw", "dyr"), ("raw", "dyr", "con"), ("raw", "con", "csv")):
    d = Path(tempfile.mkdtemp(dir=OUT))
    sel = [Path(shutil.copy(f, d)) for f in fs if f.suffix[1:] in pick]
    try:
        r = IR.read("psse", sel, {})
        print(pick, "reader OK", r.report.counts)
    except IR.ImportFormatError as e:
        print(pick, "reader refuses:", e)
    shutil.rmtree(d)
# the app service's own check
os.environ["DATABASE_URL"] = "sqlite+pysqlite:///:memory:"
os.environ.setdefault("SECRET_KEY", "t")
os.environ["PROJECTS_ROOT"] = str(OUT / "proj")
from services import model_import_service as S

d = Path(tempfile.mkdtemp(dir=OUT))
(d / "src").mkdir()
sel = [f for f in fs if f.suffix[1:] in ("raw", "con", "csv")]
for f in sel:
    shutil.copy(f, d / "src")
st = S.Staged(d, [f.name for f in sel], {}, "x")
try:
    print("app:", S.format_of(st))
except Exception as e:
    print("app format_of ->", getattr(e, "detail", e))
shutil.rmtree(d)
