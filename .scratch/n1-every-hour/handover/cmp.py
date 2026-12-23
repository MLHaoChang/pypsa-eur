# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
import json, glob, os

B = "/tmp/claude-0/s/800671698577/scratchpad/nine2/"
for p in sorted(glob.glob(B + "after/*.json")):
    n = os.path.basename(p)
    a = json.load(open(p))
    try:
        b = json.load(open(B + "before/" + n))
    except OSError:
        b = None
    print(
        n,
        a["n1"].get("verdict"),
        a["n1"].get("cases"),
        a["n1"].get("failures"),
        a["buy"].get("eur_a"),
        [x for x in a["buy"].get("bought", []) if "reactive" in x],
        a["buy"].get("unresolved"),
    )
    if b:
        for k in ("n1", "buy"):
            for f in a[k]:
                if f != "s" and a[k][f] != b[k].get(f):
                    print(
                        "   DIFF",
                        k,
                        f,
                        "\n      before",
                        str(b[k].get(f))[:400],
                        "\n      after ",
                        str(a[k][f])[:400],
                    )
