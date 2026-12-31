<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# ALT-08 — Every chat request carries 415 tool declarations; small reads take many requests

Status: needs-triage
Type: task
Baseline: master `20b89ef80`, model `claude-sonnet-5`, round one of 2026-12-31 (owner decision ASSISTANT-TEST-1)
Source: `pypsa-gui/backend/tools/run_assistant_live.py`, questions in `tools/assistant_live_scenarios.json`
Seen: every request of the round (251 requests)

## Measured (free token count, `claude-sonnet-5`, first request of a Guided turn on `eh_datacenter`)

| Part | Input tokens |
|---|---|
| 415 tool declarations | 138,149 |
| System prompt | 6,415 |
| User message with the per-turn blocks | 220 |
| Whole request | 144,784 |

Descriptions are 64 % of the tool text; the median tool is about 680 characters; the largest are `run_eh_study`, `create_component`, `ui_open_panel`, `get_results`. Caching works (cache reads show in the usage of every request after the first), yet reading that prefix again on each request was about two thirds of the round's spend, and a cold start writes all of it.

## Read loops

- Peak and mean of two loads: `get_aggregate_load` spilled the hourly series, then four `read_result` calls (8 requests for one answer, `e-mg-site`).
- `campus_grid_readiness`: the result spilled and was read back in eleven `read_result` calls (96,000 uncached input tokens in one turn, `e-dc-gridcheck`).
- A plan for a second load phase: 20 read calls, 127,000 uncached input tokens and 16,800 output tokens in one turn (`e-dc-growth`).

## To decide

- Send a core set of tools and load the rest when needed (the API's tool search with deferred loading, or the app's own `find_capabilities` path).
- Give the spilling reads a summary by default (peak, mean, energy; the readiness rows as one compact table).

## Plan for the tool declarations (agreed with GK app, 31 December)

Written by the builder session `session_01G7qCumeDMXRJNgTZxjhsx4`, which does not build it. This section covers the first point of "To decide". The summaries for the spilling reads are a separate task and are not planned here.

### How the offer is built today (master `20b89ef80`)

- `harness/providers/wiring.py`, `_tools_payload_for_profile`: profile tools, stage-only removal and project kind (`_tools_payload`), the stage allowlist (`session.stage_tools`), memory tools off in a task, the toolset (`filter_tools`), external MCP tools appended for the toolset `all`, and only for the official OpenAI host a cut to 128 (`_bounded_tools`: controls, task step, discovered, named, intent, recent, word overlap, in catalogue order). The loop then applies `_offer_for_role` and `_offer_live_fetch`.
- Every other wire gets all eligible tools: 415 declarations.
- `find_capabilities` (`services/assistant_tools.py`) searches every tool and sets `session.discovered_tools` (it replaces the set). The loop rebuilds the offer in the same turn after `find_capabilities`, `use_toolset`, `start_task`, `resume_task`, `resolve_task_step` or a project-rebinding tool. A call outside the offer is refused as `tool_not_offered` and nothing runs.
- The Anthropic wire puts one cache marker on the last tool; tools stand before the system text and the messages.
- `tests/test_assistant_tool_reachability.py` already checks, for the Anthropic wire, the official OpenAI host and a compatible host, that every tool is found by `find_capabilities` and offered on the next request. `tests/test_llm_provider_seam.py` pins that an unbound Anthropic request carries all of `_tools_payload(None)`; the selection changes that test.

### Slices, one PR each

- **S1, measuring only (built, not reviewed).** Branch `claude/offer-token-count`, commit `c95946790`, no PR. `pypsa-gui/backend/tools/count_offer_tokens.py` sizes each tool declaration and the system text, asks the provider's free token count with `--tokens` and a key, and `conversation(offers, sizes, system, turn)` models cached and uncached input over a conversation. Without a key it measured 415 declarations, 358,268 characters, system text 19,424 characters. Tests in `tests/test_count_offer_tokens.py`. Its commit message says what it does; the token figures still need a run with a key, and it has had no review.
- **S2.** A `tools:` list in the front matter of each workflow step (`harness/workflows/*.md`), with a test that each name exists in the catalogue. `find_capabilities` adds to the loaded set, bounded, and loads only names that pass the chain. A call outside the offer loads the tool (conditions 5 and 6).
- **S3.** The selection for all wires, the cache order, one stable line per tool family in the system prompt, the measurement table, the live comparison.

### GK app's verdict: GO for S1 and S2, GO for S3 with these conditions

GK app counted on `f29bd748`: 415 declarations, 368,135 characters; `CONTROL_TOOLS` is 49 tools (46,562 characters), `_PROJECT` 14 (10,939). The core is 63 tools, about 21,600 tokens.

What is sent: the core, plus the step's tools, plus what is named, matched by intent, loaded or recent. A limit only as a ceiling, counted without the core: 40 suggested; 128 in all for the official OpenAI host. No fixed number that is always filled with word matches.

1. With about 6,600 tokens of other input the core alone comes to about 28,000 tokens, so "under 30,000 for a first Guided request" is hardly reachable. Make the core smaller (experiments, comparisons and run evidence can be loaded by step or on demand), or set the target from S1's numbers.
2. Cache: any change to the tools also makes the system text and the whole history uncached on the Anthropic wire. The set must only grow within a conversation and must not be ranked anew for each message. When the ceiling is reached, remove several at once, not one per call. Measure cached and uncached input over a conversation of about ten turns, not only the first request; S3 must be cheaper there too.
3. Task turns: the tools of all open plan steps are always sent, above the ceiling if needed. Stage turns stay as they are.
4. MCP tools are outside the index, so the model could not find them once dropped. Send them always, or make them findable, and test it. The person connected them on purpose.
5. A call outside the offer: if the tool passes the chain, the refusal loads it and says "This tool is now loaded. Call it again." No detour through `find_capabilities`. A tool hidden by the toolset gets the `use_toolset` hint, a viewer's call keeps today's view-only words, an unknown name keeps today's words and loads nothing. The refusal counts towards the turn's call limit as every refusal does (F1 in `harness/loop.py`), and it must rebuild the offer, or the second call is refused again. Test both.
6. The refused call never runs by itself, and no card appears for it.
7. `find_capabilities` loads only names that pass the chain; today it also lists ineligible ones. The loaded set is emptied when the project or the toolset changes and for a new conversation. After a server restart the conversation goes on without an error.
8. `session_init.tool_count` and the list the loop checks calls against stay the same list as the one sent.
9. Live comparison: at least three runs per step before and after, since single runs vary. Report steps passed, extra calls for loading, and total tokens per step. A smaller request that needs two more rounds is no gain.
10. One switch turns the selection off without a release, for all wires but the official OpenAI host.

Security reads S2 and S3, since condition 5 changes what a refused call does. What the loading path allows: loading changes only which declarations the model sees; every loaded tool passes the same chain in the same order as today; dispatch (allowlist, guard, validators, card, handler) is unchanged; a viewer's discovered write tool stays filtered out and refused. GK app wants each PR with its full sha.

Not in the plan: the provider's own deferred loading (one wire only; it can replace the loaded tail on that wire later), shorter tool descriptions (64 % of the text; each needs a review).
