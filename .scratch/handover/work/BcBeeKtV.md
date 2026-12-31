# Builder: faster CI, assistant models (closed)

Role: builder. Session: session_01G7qCumqqr8hJTzdcBeeKtV. Written 31 December 2026, 12:15 CET. This session is closed; it builds nothing more. Open work goes to session_01G7qCunEoU4EQ21Nzw9RPkd.

## Open PR (one)

| PR | Branch | Head | State |
|---|---|---|---|
| #3612 | claude/model-settings-file | 49052933f22505bd2f1962d7640471bf758d4ab8 | GK, SECOND PASS and SECURITY OK on this head, UX not required, checks green. In batch 87 (#3646). Push nothing. #3619 (claude/assistant-address-lock) holds this head too. |

What it still needs: only that batch 87 lands. If `load_roles` or `save_profiles` in `pypsa-gui/backend/services/llm_config.py` conflicts, ask GK app, the second pass and Security again.

## Done (on master)

- #3065: backend tests in 8 shards by measured time. Times refreshed with `pypsa-gui/backend/tools/refresh_shard_times.py` in 694bf5aa03093bd8090c271a39a81e231598b8fb.
- #3457: price fields for models (RUN-COST-1). #3460: a deleted chosen model leaves none chosen (PROFILE-DELETED-1). #3461: test fixes. #3490: a deleted memory model stops the reviews (MEMORY-MODEL-1), and tests for holds at a typed price.
- Handed over on 31 December to session_01G7qCumeDMXRJNgTZxjhsx4: two-worker tests, Swiss file cache, address lock, macOS shards. See TZxjhsx4.md.

## Unpublished

Nothing that is still needed. Two local branches were left out on purpose, because their content is on master in another form: `claude/price-hold-tests` (in #3490) and the last two local commits of `claude/anthropic-sdk-auth-header` (in #3169).

## Measurements

- "Re-run failed jobs" works with the shards: in run 52485356905 only shard 6/8 ran again, and the summary counted 72,585 tests in 2,074 files, with the other seven reports from attempt 1.
- That shard had been cut off at the 120-minute limit; its second try took under 55 minutes. In ten other finished batch and master runs of 29 December the longest shard took 79 to 101 minutes, each time a different one. That points to machine speed; not proven.
- `test_microgrid_gfm_demo.py` took 3.5, 9.5 and 38 minutes in three runs; two tests make up nearly all of it (`test_the_microgrid_gets_a_recommendation_it_can_apply`, `test_the_shipped_microgrid_is_told_that_it_lacks_stored_energy`). In two files they could run on two workers.
- #3612: 706 backend tests pass (`pytest tests/test_llm*.py tests/*memory*.py tests/*dream*.py tests/test_run_model*.py tests/test_chat_api*.py` in `pypsa-gui/backend`); `scripts/coord/mutants.py` on `llm_config.py`: 7 of 7 killed.

## Known limits

- Where a memory model was deleted before #3490, the choice was already gone: those installations keep using the model for all chats for the reviews.
- Shard times are from 28 December. When the "GUI backend" job keeps warning that the shards are uneven, run the refresh tool.

## Files only I should change at the moment

None.
