<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 38c Per-stage run tools once a stage-run route exists

Status: needs-triage
Review: GK B
Blocked by: a route or runner that writes a stage record on the base project
Size: S
Source: issue 38, GK B (95) plan ruling (a), 2026-12-12.
Confidentiality: SAGC-1 and GC-TEXT-1.

## What

Issue 38 asked for run tools per stage behind confirmation cards. On the base project nothing yet writes a stage record: the only stage runners are the scenario-bundle fork's (`services/study_chain/bundle_chain.STAGE_RUNNERS`: inputs, planning), whose chat is issue 31b. The studies behind each stage already have their own carded chat tools (`run_fmea_sweep`, the solve, the sizing loop).

When a route runs one stage of the chain on the base project and writes its record, add one execution-tier tool per such route. Each tool calls the route function, so the runner and its mutation lock stay untouched. It sits behind the execution card, and its job read-back is in `harness/job_adapters.py`.

## Acceptance

- One tool per stage-run route; harness tool tests through `dispatch_tool_call`
- Refusal texts name real actions (#951)
- The route's held-by-spec parity declaration and not_via_chat entry are removed
