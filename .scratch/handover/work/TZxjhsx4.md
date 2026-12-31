# Builder: five small items (A to E)

Role: builder, commissioned by the coordinator. Session: session_01G7qCumeDMXRJNgTZxjhsx4. Written 31 December, 10:45Z. The coordinator asked this session to stop here; nothing below is being worked on by it any more.

## PRs

| Item | PR | Branch | Head on GitHub | State |
|---|---|---|---|---|
| B Swiss file cache | #3609 | claude/swiss-file-cache | 1bd096dbc937d663d88ded6435c4e1e07e1a3e20 | Settled: all reviews and the owner's yes on this head; in the open batch #3624. Push nothing. |
| D macOS gate in shards (issue 07) | #3611 | claude/macos-gate-shards-2 | dc005063d45e639cb703383850d34a89121800f9 | Settled, in the open batch #3624. Push nothing. |
| A two live workers, journeys lib | #3614 | claude/solve-queue-two-workers | 6f2d5907184372cda40d63fa2fbb92782eea27cf | All reviews and the owner's yes. "ready for batch" sent to the merge lead 08:18Z. Push nothing. |
| E template figures bind prices | #3618 | claude/template-figures-binding | 68822175f6dc6f7b2097855d8d69fd2fb1c92392 | GK, SECURITY, SECOND PASS OK. "ready for batch" sent 10:00Z. Push nothing. |
| C assistant address lock | #3619 | claude/assistant-address-lock | d5bc0c742748bc5edc56ef1e57792b5f2587a339 | GK, SECURITY, SECOND PASS, UX OK. Holds #3612 @49052933 (asked by the merge lead); all four renewed on this head; "ready for batch" sent 10:16Z. Push nothing. UX left three small text points that can wait (in its PR comment). |

Issue 13 of `.scratch/performance-2026-12-22/issues` is #3603 (another session), not mine.

## Done

- B: CI keeps the Swiss energy file under its MD5 and restores it; the rule retries twice; `test/test_data_cache.py` covers both. #3603's head a4c3cfba is merged in (asked by the coordinator).
- D: the earlier builder's commit f1de4a405 on master, plus `check_shards.py --passed-for <commit>` with the single JUnit reader.
- A: both two-worker tests assert two live workers; in the lib a lost mode click is `ModeClickLost`, which `gap()` rethrows; page state is built only on failure; the panel is awaited after the switch to Guided.
- E: `template_figures.py` creates each project through the app's create-from-template route, so prices are bound by the app's own function; `test_every_template_can_be_measured` covers every template in the list.
- C: the five points of the brief, the fix for an id that is not text (4f0786bb982a0ad15b034f1286a981de84b92e71), UX's four points, the owner's HINT-CUSTOM-1 sentence.

## Unpublished

Nothing. Every commit is on its branch on GitHub .

## Second package: assistant live tests (issues on `claude/assistant-live-tests`, `.scratch/assistant-live-tests/issues/`)

| Issue | PR | Branch | Head | State |
|---|---|---|---|---|
| ALT-01 preview never applied | #3638 | claude/preview-needs-apply | 20caac430608f85dd0fab7c235cb73f18381e58d | SECURITY OK on this head. GK app's two asks of f9b94b2f are in; its verdict and the second pass on this head are asked (10:00Z), not yet given. Then `scripts/coord/premerge.sh 3638` and "ready for batch". |
| ALT-02 denied card asked again | #3657 | claude/denied-card-words | 129b70ad37cff663f00bb5149faa0431e16495fe | Pre-push check passed. Review asked of GK app, Security and second pass (10:16Z); no verdict yet. |
| ALT-08 request size | none | claude/offer-token-count | c95946790f8ee190b87be815c18352f59702cccb | Not to be built by this session (coordinator, 10:17Z). Slice 1 (measuring tool) is on the branch, pre-push check passed, no PR, no review. The plan and GK app's ten conditions are in the issue file `08-request-size-and-read-loops.md` on `claude/assistant-live-tests` (commit 8b915cf3e). |

Both fixes are untested against a live model (no key in this container). The coordinator repeats `g-mg-prices` (#3638) and `e-mg-site` (#3657) in the next paid round once they are on master.

ALT-01: the preview result says that it shows no card; when an answer would end a turn on a stored preview with no apply call, the loop writes one app note (`history.APP_NOTE_PREFIX`) and runs one more round. ALT-02: the denial result says in words that the user declined (`confirm.USER_DECLINED`), and an identical call in the same turn gets no second card (`guards.no_progress`).

## Open, for whoever takes over

1. #3638: GK app's verdict and the second pass on 20caac43, then premerge and "ready for batch <full sha>" to the merge lead (session_01G7qCujeeqpxzhbrTjaevGt). Label `lands-in-batch` is set.
2. #3657: the three reviews, their asks if any, then the same. Label is set.
3. #3614 @6f2d5907, #3618 @68822175, #3619 @d5bc0c74: handed in, no pushes. #3609 @1bd096db and #3611 @dc005063: in batch #3624.
4. After #3611 is on master: one manual run of `desktop-macos.yaml` on master (the owner said yes to that one run); report time per Mac and the result to the coordinator. Issue 07 of `.scratch/performance-2026-12-22/issues` stays open until then.
5. When #3618 is on master: tell session_01G7qCummeaVkKLjxZdT9vfc, session_01G7qCuo5UfndinHuPvJ9Jvz and session_01G7qCunoWixL2c8KKejDsvN (they measure the hybrid template).
6. ALT-08: from the issue file; slice 1's branch can be opened as a PR after a run with `--tokens`.
7. UX's three small text points on #3619 (in its PR comment) were left for later.

## Findings not on GitHub

None open. The id finding on #3619 (GK app, Security) is fixed in 4f0786bb.

## Measurements and local results

Python is `/root/.venv-pypsa-gui/bin/python3` (no pixi in this container). `scripts/coord/prepush.sh` passed on every head in the table; on #3619 one mapped step was cut off at 600 s.

- B: `python -m pytest test/test_data_cache.py`: 17 passed, 2 skipped.
- D: `pytest tests/test_build_script_invariants.py tests/test_shard_plugin.py` in `pypsa-gui/backend`: 72 passed. No real macOS run yet.
- A: `pytest tests/test_solve_queue_concurrency.py` passes; journeys green with the changed lib: smoke-template-journey-investment, smoke-copilot-oj01, oj05, oj21, lc03-historical, lc06-d24. The nightly `template-journeys.mjs` was not run.
- E: `pytest tests/test_template_figures.py` passes; `pytest tests/template_figures.py -k "solve and (eh_ipp_hybrid or eh_microgrid)"` passes, hybrid `cost_total` -6069371.93.
- ALT-01: `pytest tests/test_preview_needs_apply.py tests/test_answer_assurance.py`: 36 passed; pre-push check passed on 20caac43. ALT-02: `pytest tests/test_denied_card_words.py`: 4 passed, and the 26 test files that name `confirmation_denied` or `no_progress` pass; pre-push check passed on 129b70ad. ALT-08 slice 1: `pytest tests/test_count_offer_tokens.py`: 6 passed; `python tools/count_offer_tokens.py`: 415 declarations, 358,268 characters, system text 19,424 characters.
- C: `pytest tests/test_llm_config.py tests/test_llm_settings_api.py tests/test_llm_provider_seam.py tests/test_unusable_active_profile.py tests/test_profile_endpoint.py tests/test_chat_profile_binding.py` pass, plus the rejected-key tests in `tests/test_chat_e2e.py`; `vitest run AssistantModelSettings`: 60 passed; `tsc` clean.

## Not done, and what it leaves (#3619)

- People without admin rights are also sent to "Settings, Assistant model".
- Anthropic's own address with a slash at the end, sent through the API, is still refused; the page sends none.
- The card of an unused entry has no Delete button.

## Files only I should change at the moment

None. This session has stopped; the branches above are free to take over.
