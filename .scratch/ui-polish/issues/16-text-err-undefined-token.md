<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Error lines use `text-err`, a colour token index.css does not define

Status: ready-for-agent
Type: bug
Model: claude-sonnet-5-5
Review: UX
Size: S
Source: UX (44), found by the DC 10a slice 2 builder on #2570

## What is wrong

`text-err` is used for RefusalLine and other error lines (at least in `IntentComparisonSection.tsx`), but `pypsa-gui/frontend/src/index.css` defines no such token; it defines `danger`. Refusals therefore render in plain grey, not the error colour.

## Acceptance

- [ ] Every `text-err` is replaced with the defined error token.
- [ ] A guard test fails on any `text-*` colour class that index.css does not define.
- [ ] Before/after shots of one refusal (.small only).
