<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 26 Report documents print an out-of-date failure-mode ranking without saying so

Status: ready-for-agent
Size: S
Review: GK A, UX
Source: GK A2 review of #3092, 2026-12-22
Evidence: read from the code; `services/reports/evidence.py` builds the table from the section payload alone
Related: 15, which makes it more likely to be seen (a study from before the changed link-outage check)

## What

The report documents print the study's `fmea_top` rows. They do not say when the study is out of date, whether the network was edited since or the link-outage check has changed. It was so before 15. The app's worksheet and the workbook's FMEA sheet do say it.

## Fix and acceptance

Say it above the table, with the cause `study_state.edited_since_cause` gives, in the words the workbook uses.

- [ ] An edit since the study is named
- [ ] A changed link-outage check is named as that, not as an edit; an edit wins when both apply
- [ ] Unknown freshness does not read as current
- [ ] A current study's report is unchanged

## Files

`pypsa-gui/backend/services/reports/evidence.py`, `pypsa-gui/backend/services/reports/docx_writer.py`

## Comments

### Plan GO with conditions, GK A2 (14), 2026-12-22

The plan: `Evidence` gets a display-only freshness field, filled by `routers/reports._current_evidence` and `routers/report_jobs._evidence_for`; `assemble._for_display` puts one sentence before the `fmea_top` caption; `evidence_hash` leaves the field out.

1. The freshness is read in the same step and under the same lock as the study's rows.
2. It says how things stood when the evidence was read. Evidence stored before this change prints "it cannot be told", never nothing.
3. A caller that holds only the report dict prints "it cannot be told" too; one that holds the record passes the freshness.
4. The sentence stands with everything that shows these rows: the table, the Pareto picture and the workbook (`results_workbook/views_adequacy.py`). List the readers here, each changed or with the reason why not.
5. Tests: the five states through the POST and the Word file; the hash equal to master's in every state; a current study's document unchanged; the job path; one each for conditions 2 and 3; one mutant that drops the field from the job path only.

Words, UX (67), 2026-12-22 (an edit wins; current shows nothing):

- edit: "The network was edited since this study, so these rows are out of date."
- changed check: "The app's link-outage check has changed since this study, so these rows are out of date." The workbook too, if it is the same constant.
- changed check, others unknown: that sentence, then "Whether the network changed as well is not known."
- unknown: "It is not known whether the network changed since this study, so these rows may be out of date."

Picture: one report preview with the changed-check sentence.
