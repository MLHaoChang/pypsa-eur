# Builder: five small items (A to E)

Role: builder, commissioned by the coordinator. Session: session_01G7qCumeDMXRJNgTZxjhsx4. Written 31 December, 10:20Z (machine clock; the earlier version's time ran ahead).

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
| ALT-01 preview never applied | #3638 | claude/preview-needs-apply | 20caac430608f85dd0fab7c235cb73f18381e58d | GK app's two asks are in (blank line between the two answers; `assurance.history_seed` leaves app notes out). Review asked on this head of GK app, Security, second pass (session_01G7qCujY1EzBBQPj3X8o9ft). The live-test session (session_01G7qCuo9ocqTVCTQhez9caU) repeats `g-mg-prices` on the branch. |
| ALT-02 denied card asked again | #3657 | claude/denied-card-words | 129b70ad37cff663f00bb5149faa0431e16495fe | Pre-push check passed; review asked of GK app, Security, second pass. |
| ALT-08 request size | none yet | none yet | | Plan agreed with GK app: GO for slices S1 and S2, S3 with ten conditions. The plan and the conditions are in the section below. |

ALT-01: the preview result says that it shows no card; when an answer would end a turn on a stored preview with no apply call, the loop writes one app note (`history.APP_NOTE_PREFIX`) and runs one more round. ALT-02: the denial result says in words that the user declined (`confirm.USER_DECLINED`), and an identical call in the same turn gets no second card (`guards.no_progress`).

## ALT-08 plan and GK app's conditions (08:40Z)

Today `wiring._tools_payload_for_profile` sends all 415 declarations except on the official OpenAI host (`_bounded_tools`, 128). Plan: S1 a measuring tool (`tools/count_offer_tokens.py`, cached and uncached input over a conversation of about ten turns) and the reachability test for every wire, no behaviour change; S2 a `tools:` list per workflow step with a test that each name is in the catalogue, `find_capabilities` adds to the loaded set, and a call outside the offer loads the tool; S3 the selection for all wires.

Conditions for S3: send the core (`CONTROL_TOOLS` + project tools, 63) plus step tools, named, intent, loaded, recent; a ceiling of 40 counted without the core, 128 in all on the official OpenAI host. Make the core smaller or set the token target from S1's numbers. The set only grows within a conversation and is not ranked anew per message; at the ceiling remove several at once. Tools of all open plan steps are always sent; stage turns stay. MCP tools are always sent or made findable, with a test. A call outside the offer that passes the chain is refused with "This tool is now loaded. Call it again.", counts towards the turn's call limit, rebuilds the offer, never runs by itself and shows no card; a toolset-hidden tool gets the `use_toolset` hint, a viewer today's words, an unknown name today's words. `find_capabilities` loads only names that pass the chain; the loaded set is emptied on a project or toolset change and for a new conversation; a restart must not break the conversation. `session_init.tool_count` and the list calls are checked against stay the list that is sent. Live comparison with at least three runs per step, reporting steps passed, loading calls and total tokens. One switch turns the selection off for all wires but the official OpenAI host. Security sees S2 and S3.

## Next steps, and what I wait for

1. #3638 and #3657: verdicts, then premerge and "ready for batch". The live-test session was inactive at 10:17Z (message refused); the coordinator is asked who repeats `g-mg-prices` and `e-mg-site`.
2. (done: both PRs are open)
3. ALT-08 S1, then S2, then S3.
4. After #3611 is on master: start one manual run of `desktop-macos.yaml` on master (the owner said yes to that one run) and report time per Mac and the result to the coordinator. Issue 07 stays open until then.
5. When #3618 is on master, tell session_01G7qCummeaVkKLjxZdT9vfc, session_01G7qCuo5UfndinHuPvJ9Jvz and session_01G7qCunoWixL2c8KKejDsvN.
6. Hand-off note to the coordinator at the end.

## Findings not on GitHub

None open. The id finding on #3619 (GK app, Security) is fixed in 4f0786bb.

## Measurements and local results

Python is `/root/.venv-pypsa-gui/bin/python3` (no pixi in this container). `scripts/coord/prepush.sh` passed on every head in the table; on #3619 one mapped step was cut off at 600 s.

- B: `python -m pytest test/test_data_cache.py`: 17 passed, 2 skipped.
- D: `pytest tests/test_build_script_invariants.py tests/test_shard_plugin.py` in `pypsa-gui/backend`: 72 passed. No real macOS run yet.
- A: `pytest tests/test_solve_queue_concurrency.py` passes; journeys green with the changed lib: smoke-template-journey-investment, smoke-copilot-oj01, oj05, oj21, lc03-historical, lc06-d24. The nightly `template-journeys.mjs` was not run.
- E: `pytest tests/test_template_figures.py` passes; `pytest tests/template_figures.py -k "solve and (eh_ipp_hybrid or eh_microgrid)"` passes, hybrid `cost_total` -6069371.93.
- ALT-01: `pytest tests/test_preview_needs_apply.py`: 7 passed; pre-push check passed. ALT-02: `pytest tests/test_denied_card_words.py`: 4 passed.
- C: `pytest tests/test_llm_config.py tests/test_llm_settings_api.py tests/test_llm_provider_seam.py tests/test_unusable_active_profile.py tests/test_profile_endpoint.py tests/test_chat_profile_binding.py` pass, plus the rejected-key tests in `tests/test_chat_e2e.py`; `vitest run AssistantModelSettings`: 60 passed; `tsc` clean.

## Not done, and what it leaves (#3619)

- People without admin rights are also sent to "Settings, Assistant model".
- Anthropic's own address with a slash at the end, sent through the API, is still refused; the page sends none.
- The card of an unused entry has no Delete button.

## Files only I should change at the moment

Until #3619 has its OKs: `pypsa-gui/backend/services/llm_config.py`, `pypsa-gui/backend/routers/chat.py` (`_profile_out`, `GET /settings/llm`), `pypsa-gui/frontend/src/components/AssistantModelSettings.tsx`. Until #3638 and ALT-02 land: `harness/loop.py` (`_run_turn_body`), `harness/edit_routing.py`, `harness/history.py`, `harness/confirm.py` (`_deny`), `harness/guards.py`. For ALT-08: `harness/providers/wiring.py`, `harness/toolsets.py`. Until #3614 and #3618 land: `pypsa-gui/frontend/scripts/template-journeys-lib.mjs`, `pypsa-gui/backend/tests/template_figures.py`.
