<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 21 Products view: two sections share one heading, and process units read as title-cased ids

Status: needs-triage
Model: claude-sonnet-5-5
Review: UX
Blocked by: none
Size: S
Source: #2487 review (UX 43), real-app shots `.scratch/guided-results/shots/gr10/`. Pre-existing (guided-results 09), not caused by #2487.

## Problem

- **Duplicate headings.** `ProductsTab.tsx` titles each product section `productName(p.carrier || p.bus)`. In the Mining Concentrator template, `ore_rom` and `ore_fine` share the carrier `ore`, so two sections both read "ore" and cannot be told apart (`products-no-synthesis-note.small.png`).
- **Raw ids as unit names.** The running-share tile labels a process unit with `unitWords(u.name)`, a title-cased engine id: the ammonia template shows "Haber bosch running" (`products-ammonia-light.small.png`) where the catalogue's name is "Haber-Bosch".

## Acceptance criteria

- [ ] Two product buses with the same carrier get distinct section headings (from the bus's display name, or carrier plus a distinguishing word), never the same text twice.
- [ ] A process unit's tile names it by its catalogue/display name ("Haber-Bosch running"); a raw id is shown only when no display name exists.
- [ ] Vitest with hand-written literals for both; a real-app shot of the concentrator and ammonia Products views.
