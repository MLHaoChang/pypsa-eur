import re
p=".scratch/gridspine-coherence-2026-12-22/README.md"; t=open(p).read()
def fix(m):
    a,b=m.group(1),m.group(2)
    if a.startswith("|"): return b+a
    assert " 25 was added while 13 was built." in b
    return a.rstrip("\n")+" 25 was added while 13 was built.\n"
t,n=re.subn(r"<<<<<<< [^\n]*\n(.*?)=======\n(.*?)>>>>>>> [^\n]*\n",fix,t,flags=re.S); assert n==2
open(p,"w").write(t)
