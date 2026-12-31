# An older island check of a run can stay current after the typed-transformer fix

Status: needs-triage
Severity: minor, rare. It needs a microgrid run with a sized transformer that has a type, added by the user
Found: GK GridSpine in the review of #3501, 2026-12-29

Before #3501 the island check held a sized transformer with a type at its type's rating, not at the size it was built with. One built at 20 MVA could carry 40, so "survives" could be wrong.

The run's record (`services/run_actions.py::mg_outcome`) is current when the network's edit counter and the island settings are unchanged. It does not look at the solve rules. The rule `typed_transformer_impedance` makes the plan itself read as out of date only where the solve had the island limits on, ran period by period (myopic), had units that switch on and off, or the entered size is not the type's rating times its parallel units (`built_rings.typed_transformer_changes_a_plan`). With none of these, an old "survives" stays and nothing on the plan points to it. With one of them the plan reads as out of date, but the check's own record still reads as current.

To decide: let `mg_outcome` ask the solve rules too, or write the check's own version into its record.
