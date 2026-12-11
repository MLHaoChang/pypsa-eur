* Fix(pypsa-gui): A cancelled or failed effectful step in a plan without a brief no longer re-runs at once; it waits for `resolve_task_step(retry)` as in brief plans.
