# DC 27 PR1 (#3068) hand-off

Branch `claude/dc27-dispatch-backend-pr1`, head 2f2cfe93d09ac8223072398b5070b147c2fdeb5f. No OKs yet.
Open: GK A2 F1–F5 (PR comment 7941391803) and second pass 1–5 (PR comment 7941279189). Both want one push and then the full SHA.

## View on each ask

- **F1 / SP1 (idle links → empty `links_t.p0`)**: agree. In `cfe_score.compute_cfe_score`, `link_nan` should treat `p0 is None` (an empty frame after reopen) as "all links idle": zero flow and no NaN, with no missing reason. A link missing from a *non-empty* `p0` still records the reason. Replace `test_no_link_dispatch_at_all_serves_no_rows` (it pins the wrong behaviour) with a real save/reload test: `n.export_to_netcdf` then `pypsa.Network(path)`, and assert the rows are equal before and after. Check the import links the same way.
- **F2 (missing non-clean unit)**: agree. In `gen()`, a missing name that is not a clean unit should set `nan[:] = True`, not be skipped. Then `site_nan & (exp > 0)` nulls the export hours. Update `test_a_missing_non_clean_unit_still_serves_rows`: rows are still served, but clean and matched are null where export > 0.
- **F3 (engine NaN → 0)**: agree. In `_by_carrier` and the import sum, use `groupby(...).sum(min_count=1)`, or carry a NaN mask, and store `None` where any summed member is NaN. Shed also goes through `_dispatch`. Test all four kinds. The view already counts None as `null_values`.
- **F4 / SP5 (noise picks the window)**: agree. When `covered()` is true for the event, call `worst_window` with shed zeroed (cost, then earliest). Compare picker values with a tolerance (`np.isclose`, rtol 1e-9 plus atol scaled to the max), in `worst_window` and in the `_hourly` lexsort keys (round to a tolerance grid before the lexsort). These two asks are one change.
- **F5 (label units)**: agree. `_hour_label` should build the timestamp through `pd.Timestamp(key)` or the index's own unit, not `np.datetime64(key, 'ns')`. Test us and s indexes, each with and without a timezone.
- **SP2 (`curtailment_not_established`)**: agree. The `hour_load_nan` line in the loop is dead. Set `hour_load_nan[:] = True` where the curtailment flag says it is not established, and add a test.
- **SP3 (baseload PPA without `baseload_mw`)**: agree. Null clean and matched for every hour when a baseload PPA has no MW, rather than adding 0. Add a test.
- **SP4 (untested NaN rules)**: add one test each for an off-site unit with NaN at one snapshot and a grid CFE share with NaN at one snapshot. Each nulls clean and matched in that hour only.

After the fixes: rerun `scripts/coord/mutants.py` on the three modules in a separate worktree, and update the PR body (survivors; drop the L281 note). Push once and send the SHA to GK A2 `session_01G7qCumC1GWdtqbJxidEdjd` and the second pass `session_01G7qCunzYF87BangyRFgVtC`. With both OKs, send `ready for batch <sha>` to merge lead (3) `session_01G7qCuiejXLJ1vjkHp5zzjq`. After the merge, give the PR2 session `session_01G7qCuka2odrvpvVUh8KErh` the payload described in the PR body.
