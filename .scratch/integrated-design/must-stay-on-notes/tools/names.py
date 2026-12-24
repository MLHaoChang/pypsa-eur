# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
import subprocess,sys,re
wt,*ps=sys.argv[1:]
g=lambda *a:subprocess.run(["git","-C",wt,*a],capture_output=True,text=True).stdout
for p in ps:
    n=0
    for f in g("ls-tree","-r","--name-only",p,"--","pypsa-gui").splitlines():
        if "/test" not in f or not re.search(r"\.(py|tsx?|jsx?)$",f): continue
        a=g("show",f"{p}:{f}")
        try: b=open(f"{wt}/{f}").read()
        except FileNotFoundError: print(p,"FILE GONE",f); continue
        if a==b: continue
        rx=r"^\s*(?:async )?def (test\w+)" if f.endswith("py") else r"(?:it|test)\(\s*(['\"`].*?['\"`])"
        x=set(re.findall(rx,a,re.M))-set(re.findall(rx,b,re.M)); n+=1
        if x: print(p,f,len(x),sorted(x))
    print(p,"changed test files:",n)
