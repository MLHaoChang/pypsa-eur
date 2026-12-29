# A transformer with a type and a fixed size: the solve and the load-flow table use different limits

Status: needs-triage
Severity: minor. The solve errs on the safe side, the loading figure does not
Found: GK A2 and GK GridSpine in the review of the E1-64 plan, 2026-12-29

A transformer of type "40 MVA 110/20 kV", not sized by the solve, with 80 MVA entered as its size.

| | Limit used |
|---|---|
| Solve, with 1 or 2 parallel units | 40 MVA: 70 MW of load behind it get 40 MW through it |
| Loading in the asset results (`br_loading`, on `s_nom_opt`) | 40 MVA |
| Load-flow summary (`loadflow_summary._rating`, on `s_nom` when the size is fixed) | 80 MVA, so a transformer at its limit reads as 50 % loaded |

PyPSA writes the type's rating over `s_nom` in every solve (`apply_transformer_types`), whatever `num_parallel` is. The app puts the entered size back afterwards.

To decide: which size counts, the entered one or the type's rating times `num_parallel`. The solve, both loading figures and the form should then use the same one.
