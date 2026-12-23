import sys,os,pathlib,hashlib
sys.path.insert(0,os.getcwd()); import tests.gridspine.test_campus_bundle as T
out=pathlib.Path(sys.argv[1]); out.mkdir(parents=True,exist_ok=True)
_c,b=T.bundle(out)
got={p.relative_to(b.path).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in b.path.rglob("*") if p.is_file()}
diff={k:(T.MASTER_SHA256.get(k),got.get(k)) for k in set(got)|set(T.MASTER_SHA256) if T.MASTER_SHA256.get(k)!=got.get(k)}
print(b.path,sorted(diff))
if len(sys.argv)>2:
    assert set(diff)=={"manifest.json","emt/manifest.json","emt/thevenin_stages.csv","emt/thevenin_set.json"},diff
    p="tests/gridspine/test_campus_bundle.py"; s=open(p).read()
    for a,c in diff.values(): assert s.count(a)==1; s=s.replace(a,c)
    open(p,"w").write(s)
