# A Monte Carlo run or a sweep made before Run LOPF reads as the solve shown after it

Status: needs-triage
Severity: major (GK A (72): a wrong comparison in the most ordinary order of work)

Found by the second pass on #3085. The same on master before it.

A record names the solve it measured (`solve_source`, `services/study_solve.py`). Every solve of the user's own, and the unsolved network, is named "live", so `solve_match` cannot tell one from another. Run LOPF does not raise the edit counter, so `edited_since_study` stays false too.

On the data-centre template with no study: run Monte Carlo on the unsolved network, then install a solve that builds the genset. The COPT goes from LOLE 0.0658 h to 0.00198 h. The Monte Carlo run keeps `edited_since_study: false` with no `solve_note`, and the comparison table keeps its "rows align" tooltip.

What to do: give each dispatch solve of the user's own its own name (its run id or finish time) in `solve_name`, and "unsolved" to the network with none. A record stamped "live" before that reads as not recorded.

## Comments
