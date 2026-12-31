# State note eR6JHCau: builder of task 25 (one plan) and the data centre losses

Successor of KKejDsvN. Order: slice 2, slice 1, the losses (DC-LOSSES-1), #3447, issue 53, then the plan's next slices.

| Work | Where | State |
|---|---|---|
| Slice 2, one predicate for stages | #3637 @e13131d036 | GK OK, Security OK; second pass asked of SP18 |
| Slice 1, lock of the templates' figures | #3661 @1ea5ea4a3e, stacked on #3618 | open; GK A2 asked (tests only) |
| Losses, finance slice | `claude/dc-losses-finance`, on #3327 @ac702d0429 | reviewed, findings fixed locally; mutation run and prepush, then its pull request (GK, second pass, GK finance) |
| Losses, template values | not started | after the finance slice and the lock; the before/after table goes to the coordinator before it lands |
| #3447 | @0782fc2b4e | waits for the merge lead's word on #3560's new head; then join once and renew GK app, second pass app, Security |
| Issue 53 | `claude/loops-judge-every-stage` @f20f38bccb (tests only) | waits until #3317 has taken in master; GK A2's conditions are in `KKejDsvN.md` |

## For the next one

- Slice 3 needs the lock of slice 1.
- `_import_capacity` (`finance_case.py`) counts an import link the owner builds as if the site had it anyway. That is older than the losses and is left alone; GK finance decides.
- DC-LOSSES-1 is not in `docs/agents/owner-decisions.md` yet; the code cites it.
- Second half of slice 2: the remaining guards are listed in `claude-one-predicate-for-stages.md` on its branch.
