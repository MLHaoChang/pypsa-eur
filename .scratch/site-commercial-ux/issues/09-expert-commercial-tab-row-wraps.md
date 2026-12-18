<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 09 The Expert Commercial & parties tab row wraps onto a second line

Status: needs-triage
Blocked by: none
Source: UX 42's review of #2489 (UX NOT OK @72dac35c, follow-up list); shot `.scratch/site-commercial-ux/shots/k1/3-expert-s7-light.small.png`.
Review: UX.

## Problem

In Expert, the Commercial & parties panel (`pypsa-gui/frontend/src/pages/economics/EconomicsPanel.tsx`, the `role="tablist"` row) holds six tabs: Prices & tariffs, Contracts & PPAs, Markets & value streams, Finance, Parties and Asset costs. At the panel's default width the row wraps, and "Asset costs" sits alone on a second line, so the tab row reads as two groups.

## What done looks like

The six tabs fit on one line at the panel's default width, or overflow in a way the UX reviewer accepts (shorter tab words, a scrolling row, or Asset costs moved out of the row). Light and dark shots at the default width.
