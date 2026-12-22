"""mutants.py on shard k of n: python mutshard.py <worktree> <k> <n> <src> <target>"""
import sys, os
wt, k, n, src, target = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4], sys.argv[5]
os.chdir(wt); sys.path.insert(0, wt + "/scripts/coord")
import mutants as m
assert str(m.REPO) == os.path.realpath(wt), m.REPO
full = m.mutants
m.mutants = lambda *a, **kw: [x for i, x in enumerate(full(*a, **kw)) if i % n == k]
sys.exit(m.main([src, target, "--timeout", "400"]))
