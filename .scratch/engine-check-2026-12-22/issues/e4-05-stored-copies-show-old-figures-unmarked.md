<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-05 — Stored copies of a study can show figures from before a correction without a mark

Status: needs-triage
Rank: B
Area: E4, stored results

**What is wrong.** #3111 (E4-02, E4-03) marks an energy hub study that an app update has made out of date. The mark is read from the study record of the open project. Copies made from a study before the update do not read it. They can still show the old expected shortfall and verdict without a word.

**Where.** None of these was fixed in #3111:

- saved report documents (Word files and stored report revisions)
- **reports made now from an old study**: `routers/reports.py` takes the stored `eh_study` record and adds no mark, so a new report shows the old figures as current (found by the second pass on #3111)
- exported workbook files
- decision studies
- run evidence
- older project snapshots, beyond the study record they carry in `results_state.pkl`

A file that has left the app cannot be marked. The question there is whether a new export or a comparison with it says so.

**How the mark works.** `services/adequacy/engine_revision.py`: a new study record carries `ENGINE_REVISION` under `ENGINE_KEY`. `outdated(record, n)` says whether an older record's figures may have changed, and `study_state.corrected_since(record)` asks it for the open project. A copy that kept neither the revision nor the record can only be dated by its time of creation.

**Fix.** For each place: does it store reliability figures, does it keep the study's revision, and does a reader see it beside a current figure? Where yes, store the revision with the copy and show the same cause as the study does ("An app update corrected the reliability calculation after the study ran.").

**Test.** For each place that keeps its figures in the project: a copy made from a study without `ENGINE_KEY`, on a network with a size that is not a whole number of MW, reads as out of date. One made at the current revision does not.
