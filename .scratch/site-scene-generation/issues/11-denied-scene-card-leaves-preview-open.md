<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# A denied 3D site card leaves its preview open, and Resume offers it again

Status: ready-for-agent → fixed in PR (claude/site-scene-11-deny-cancels-preview)
Type: task
Found by: SC-07 S7 journey evidence (`.scratch/site-scene-generation/sc-07/evidence/s7/journey-5-no-provider-*.png`)

## What happens

The chat prepares a 3D site mapping (`site_scene_prepare`) and shows the `site_scene_apply` card. The user presses Deny. Nothing is bound (checked through the scene route). The preview itself stays `ready` until its TTL ends, so after a reload the Site 3D companion's Resume line reads "Found: a mapping to the model you prepared, not applied yet." with "Review it in chat ›".

The words are true, but the user just declined that change. Only `cancel_task` (S5b 2a) cancels a chat-prepared preview today; a plain Deny does not.

## Question for triage

Should a Deny on a `site_scene_apply` card cancel its own preview through the owner-scoped G4 cancel? Or should Resume leave out a preview whose card was denied? Either one touches the confirmation path (GK B) and the Resume words (UX). The confirmation path may be in `harness/loop.py`, which is frozen while #2202 is open.

## Ruling (GK B, 108, 2026-12-19): option A

A Deny on a `site_scene_apply` card cancels that card's own preview through the owner-scoped G4 cancel, the same function `cancel_task` uses. The preview's own status stays the single truth; B would need a second persisted "denied" record that Resume must consult, lost if kept in memory.

On Deny the confirm path calls the G4 cancel with the card's bound preview id, under the denying user's owner scope. It is idempotent: an applied, cancelled or expired preview is a no-op. If the cancel fails the Deny still completes; the failure is logged and the preview falls back to its TTL. No Resume wording change.

Fix: `harness/confirm.py` (`_cancel_denied_scene_preview`). Tests: `tests/test_sc07_scene_tools.py` (deny section).
