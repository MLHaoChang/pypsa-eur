<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 08 — No page says that a stored energy hub study is out of date after a solve rule changed

Status: needs-triage
Found by: UX, in the review of #3182. It holds for every solve rule (#3181, #3182, #3201, E1-07).

## What

The stored study knows it: `eh_report.report_freshness` returns stale with the reason `solve_rules` (`inputs_freshness` in the report). No page reads that field. Only the cost per MWh has a note of its own. The reliability figures and the goal beside it still look current, although they were worked out under the older rule.

## Done when

- The page of the hub study says: "Out of date: the app now solves this project more accurately. Run the study again."
- The other reasons of `inputs_freshness` have their own sentence, and a current study says nothing.
- A test shows the sentence for a study stored before a rule, and none after a new run.
