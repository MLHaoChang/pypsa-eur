<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 30 The planning study carries batteries and process links

Status: needs-triage
Size: L
Review: GK A
Source: issue 10, which refuses them by name
Evidence: READ-ONLY
Related: 10, 23

## What

A project whose battery, store or process link exchanges power cannot be studied. The refusal can be lifted one type at a time, once every stage after the dispatch has what it needs.

| Needed by | Battery (StorageUnit, or Store plus Links) | Process link drawing power | Link between two grid buses |
|---|---|---|---|
| Dispatch and loads tables | signed MW per hour, a row of its own | MW per hour, reactive power | MW at both ends, losses |
| Load flow | converter reactive limits or power factor | power factor | converter reactive limits at both ends |
| Short circuit and strength | converter MVA and fault current | motor or rectifier contribution | converter MVA at both ends |
| N-1 and N-2 | outage of the unit | loss of the load | outage of the link |
| RAW and DYR | generator record and a converter model | load record | two-terminal or VSC record |

An idle one is not modelled either. A battery, store or link that exchanges at most 0.1 MW passes with a note under "About the dispatch source", but the study leaves out its fault contribution and its outage. A converter that is connected and idle still feeds a fault.

## Fix and acceptance

Needs a slice plan and the gatekeeper's GO. Suggested first slice: process links drawing power at a bus that already carries load.

- [ ] A type is carried through every stage in the table, or stays refused by name
- [ ] An idle one is modelled too: its fault contribution and its outage are in the study, and the note that they are left out is gone
- [ ] Converter and power-factor values are stated or asked for, never defaulted silently

## Files

`gridspine/producers/pypsa_nodal.py`, `gridspine/static/loadflow.py`, `gridspine/static/shortcircuit.py`, `gridspine/handoff/`
