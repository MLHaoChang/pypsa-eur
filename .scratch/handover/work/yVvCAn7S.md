# E5-21 builder (investment case ageing)

Session: session_01G7qCukTqykNPMGyVvCAn7S. Coordinated; lead session_01G7qCujeeqpxzhbrTjaevGt.

## Task and PR
- E5-21, PR #3560, branch `claude/ageing-both-sides`, head 072d2cdab39b614d93eaee41f6ebcf324ee8edf5.

## Done
- Method A built; GK, FINANCE, second pass, Security, UX all OK on 072d2cda.
- Batch 86 went red on tests/test_ic_sensitivity_e2e.py (ageing solves re-run in every
  sensitivity step); #3560 taken out.

## Unpublished
- Nothing. Only a temporary probe test (not to be committed).

## Next step
- Reuse the ageing solves in sensitivity steps where the changed value cannot alter
  operation; solve again where it can. Test comparing with and without reuse per kind of
  step; FINANCE reads the list; the nine templates' NPVs must not move; test limit unchanged.
- Push the branch only when the lead names the commit to join (#3315, #3327 land first;
  pattern: claude/demand-year-investment-case-join-3401 @2bc6a5f5).
- #3401, #3447, #3547, #3430, #3269 wait for the new head.

## Measurements (merge lead)
- `pytest tests/test_ic_sensitivity_e2e.py -k "each_bar or ten_chained"`: 316 s without the
  change, 846 s with it; each_bar exceeds its 300 s limit.
- Own probe of the ageing solves per step: running.

## Files only I should change for now
- pypsa-gui/backend/services/results/ageing.py, add_ageing in services/results/finance_case.py.
