# Builder: five small items (A to E)

Role: builder, commissioned by the coordinator. Session: session_01G7qCumeDMXRJNgTZxjhsx4. Written 31 December, 08:05Z.

## PRs

| Item | PR | Branch | Head on GitHub | State |
|---|---|---|---|---|
| B Swiss file cache | #3609 | claude/swiss-file-cache | 1bd096dbc937d663d88ded6435c4e1e07e1a3e20 | Settled: all reviews and the owner's yes on this head; in the open batch #3624. Push nothing. |
| D macOS gate in shards (issue 07) | #3611 | claude/macos-gate-shards-2 | dc005063d45e639cb703383850d34a89121800f9 | Settled, in the open batch #3624. Push nothing. |
| A two live workers, journeys lib | #3614 | claude/solve-queue-two-workers | 6f2d5907184372cda40d63fa2fbb92782eea27cf | GK app OK, GK merge rules clearance, SECURITY OK. Lacks SECOND PASS (asked of session_01G7qCuo2Nt1LAKgWndJ6jns, 07:34Z), then the owner's yes (gate file `template-journeys-lib.mjs`). |
| E template figures bind prices | #3618 | claude/template-figures-binding | 68822175f6dc6f7b2097855d8d69fd2fb1c92392 | SECURITY OK. Lacks GK app (its test was running at 07:50Z) and SECOND PASS (asked 07:34Z). |
| C assistant address lock | #3619 | claude/assistant-address-lock | f1e66a1b077f72cc8af5cc108a980988888af076 | Pushed 08:02Z. Renewals asked on this head from GK app, Security, UX (stored, UX was not running), second pass. |

Issue 13 of `.scratch/performance-2026-12-22/issues` is #3603 (another session), not mine.

## Done

- B: CI keeps the Swiss energy file under its MD5 and restores it; the rule retries twice; `test/test_data_cache.py` covers both. #3603's head a4c3cfba is merged in (asked by the coordinator).
- D: the earlier builder's commit f1de4a405 on master, plus `check_shards.py --passed-for <commit>` with the single JUnit reader.
- A: both two-worker tests assert two live workers; in the lib a lost mode click is `ModeClickLost`, which `gap()` rethrows; page state is built only on failure; the panel is awaited after the switch to Guided.
- E: `template_figures.py` creates each project through the app's create-from-template route, so prices are bound by the app's own function; `test_every_template_can_be_measured` covers every template in the list.
- C: the five points of the brief, the fix for an id that is not text (4f0786bb982a0ad15b034f1286a981de84b92e71), UX's four points, the owner's HINT-CUSTOM-1 sentence.

## Unpublished

Nothing. Every commit is on its branch on GitHub.

## Next steps, and what I wait for

1. #3619: verdicts of GK app, Security, UX and second pass on f1e66a1b. Then `scripts/coord/premerge.sh 3619` and "ready for batch <sha>" to the merge lead. If UX still does not start, ask again with one short message.
2. #3614: when SECOND PASS is OK, one line to the coordinator for the owner's yes on 6f2d5907; then premerge and "ready for batch".
3. #3618: when GK app and SECOND PASS are OK, premerge and "ready for batch". When it is on master, tell session_01G7qCummeaVkKLjxZdT9vfc and session_01G7qCuo5UfndinHuPvJ9Jvz (they measure the hybrid template).
4. After #3611 is on master: start one manual run of `desktop-macos.yaml` on master (the owner said yes to that one run) and report time per Mac and the result to the coordinator. Issue 07 stays open until then.
5. Optional, asked by the earlier builder: once #3612 is on master and only if #3619 has not got its OKs yet, add the parameters None and [] to `test_a_malformed_roles_map_fails_by_name_never_the_active_profile`.
6. Hand-off note to the coordinator at the end.

## Findings not on GitHub

None open. The id finding on #3619 (GK app, Security) is fixed in 4f0786bb.

## Measurements and local results

Python is `/root/.venv-pypsa-gui/bin/python3` (no pixi in this container). `scripts/coord/prepush.sh` passed on every head in the table; on #3619 one mapped step was cut off at 600 s.

- B: `python -m pytest test/test_data_cache.py`: 17 passed, 2 skipped.
- D: `pytest tests/test_build_script_invariants.py tests/test_shard_plugin.py` in `pypsa-gui/backend`: 72 passed. No real macOS run yet.
- A: `pytest tests/test_solve_queue_concurrency.py` passes; journeys green with the changed lib: smoke-template-journey-investment, smoke-copilot-oj01, oj05, oj21, lc03-historical, lc06-d24. The nightly `template-journeys.mjs` was not run.
- E: `pytest tests/test_template_figures.py` passes; `pytest tests/template_figures.py -k "solve and (eh_ipp_hybrid or eh_microgrid)"` passes, hybrid `cost_total` -6069371.93.
- C: `pytest tests/test_llm_config.py tests/test_llm_settings_api.py tests/test_llm_provider_seam.py tests/test_unusable_active_profile.py tests/test_profile_endpoint.py tests/test_chat_profile_binding.py` pass, plus the rejected-key tests in `tests/test_chat_e2e.py`; `vitest run AssistantModelSettings`: 60 passed; `tsc` clean.

## Not done, and what it leaves (#3619)

- People without admin rights are also sent to "Settings, Assistant model".
- Anthropic's own address with a slash at the end, sent through the API, is still refused; the page sends none.
- The card of an unused entry has no Delete button.

## Files only I should change at the moment

Until #3619 has its OKs: `pypsa-gui/backend/services/llm_config.py`, `pypsa-gui/backend/routers/chat.py` (`_profile_out`, `GET /settings/llm`), `pypsa-gui/frontend/src/components/AssistantModelSettings.tsx`. Until #3614 and #3618 land: `pypsa-gui/frontend/scripts/template-journeys-lib.mjs`, `pypsa-gui/backend/tests/template_figures.py`.
