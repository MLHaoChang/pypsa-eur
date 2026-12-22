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
