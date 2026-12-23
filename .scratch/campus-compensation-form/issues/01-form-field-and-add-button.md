<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01: Add the proposed compensation to the campus file without typing it

Status: needs-triage

Found while fixing E6-01. GK A2 asked for it as an issue of its own.

The grid readiness row "Reactive power range at the PoC" warns until the site has the compensation that the campus study proposes. Today the user copies an entry from the row's note into the text of the campus file (Grid study page, Campus file, Text view). The form has no field for `compensation`.

## Fix

- A list of compensation entries in `CampusFileForm.tsx`: name, bus, kind, Mvar and, for a capacitor bank, steps.
- A button "Add the proposed bank" beside the row and beside the campus study's compensation table. It writes the same entry as the note (`campus_reactive.proposed_entries`) and marks the study out of date.

## Test

A site that warns gets the bank with the button and passes after the next campus study.
