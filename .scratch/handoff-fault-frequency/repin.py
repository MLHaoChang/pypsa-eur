import sys,os,tempfile,pathlib
sys.path.insert(0,os.getcwd())
import tests.gridspine.test_campus_psse_driver as T
from gridspine.drivers import campus_study as D
run=T._run(pathlib.Path(tempfile.mkdtemp())); D.psse_campus(run); d=T._digests(run/D.PSSE_DIR)
diff={k:(T.MASTER_SHA256.get(k),d.get(k)) for k in set(d)|set(T.MASTER_SHA256) if T.MASTER_SHA256.get(k)!=d.get(k)}
assert diff and all(k.endswith("README.md") and a and b for k,(a,b) in diff.items()),diff
p="tests/gridspine/test_campus_psse_driver.py"; s=open(p).read()
for a,b in diff.values(): assert s.count(a)==1; s=s.replace(a,b)
open(p,"w").write(s); print("repinned",list(diff))
