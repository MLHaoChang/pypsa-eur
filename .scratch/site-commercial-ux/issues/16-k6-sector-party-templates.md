<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 16 Sector party templates (K6)

Status: ready-for-agent
Owner: SCU04-K4K5-1.
Blocked by: none (K4 and K5 merged).
Design: `.scratch/project-workflow/commercial-finance.md` §7 row K6 and §7e (line 130, C8: sector party templates "next to today's five"). Parent: issue 04.
Model: opus. Review: UX, plus GK B (the builders write `ValueFlowConfig` and draft contracts).
Size: M (four builders, each with its own roles and draft-contract rules, plus the picker and the version-pin fixture). Split before building: K6a data centre and C&I, K6b e-mobility and IPP, or one PR per template.

## Problem

The party board offers five structures: single owner, behind-the-meter PPA, landlord and tenant, DSO and developer, energy hub. A data centre, an e-mobility charge-point operator, a commercial and industrial (C&I) site and an independent power producer (IPP) must build their parties by hand.

## User-visible impact

In the party designer, a user picks a sector template and gets the right parties, asset owners and priced-later draft contracts for that kind of site, in the board's own words.

## Acceptance criteria

- [ ] Four new entries in `TEMPLATES` (`value_flow_templates.py`): data centre, e-mobility, C&I, IPP. Each has a one-line owner-approved structure (parties, roles, who owns which asset class) written in this file before code. Open question for the owner if the design does not give it: who the second party is in each.
- [ ] Each follows the module's rules: never change `site_party`, never save a contract (money fields `null` drafts with `draft_needs:`), own only site-side assets, externals listed, `template_version` pinned.
- [ ] The picker (`designerModel.ts`, `types.ts`, `ParticipantsDesigner`) lists the nine templates in board words, with no ids.
- [ ] Hand-oracle test per template on a small network (parties, owners, notes, drafts); the fixture's version and code hash are updated in the same change.
- [ ] `template_status` reports edited, stale and outdated for the new templates as for the old.
- [ ] Real-app run: build each template on a site and read it on the board.

## Likely files

`pypsa-gui/backend/services/commercial/value_flow_templates.py`, `models/commercial.py` (template name literal), `harness/catalogue.py` (name list only), `pypsa-gui/frontend/src/pages/commercial/designerModel.ts`, `ParticipantsDesigner.tsx`, `api/types.ts`, `backend/tests/test_value_flow_templates.py`.

## Not here

Contract editors and offsite PPA cards (K7). Do not edit open builders' files: DC COH 12b (`eh_templates`, ledger).
