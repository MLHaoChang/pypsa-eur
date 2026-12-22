Delete this folder before the PR opens.

Mutant tools: cov.sh + covctx.py map tests to lines (coverage 7.6.10 in a scratch folder, PYTHONPATH appended, never replaced);
mut_plan.py lists the mutants with only the tests that reach them; mut_work.py <worktree> runs them, four worktrees at a time.
mut_plan2.py re-runs the survivors of pass 1. Paths in them point at the old scratch folder: change S. The hand mutants of
partial_dispatch.py for `sizes`, `_NOM_TRIPLES`, nothing_written and objective.py no longer apply.
