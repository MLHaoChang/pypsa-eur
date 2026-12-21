<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 14 A `read_only` chat rule makes a denied card's preview cancel fail

Status: needs-triage
Type: task
Found by: issue 13 (noted there as "Related, not in scope"); `harness/confirm.py` `_cancel_denied_scene_preview`
Confidentiality: SAGC-1 and GC-TEXT-1. Generic engineering only.

## What happens

Since #2990 a Deny on a `site_scene_apply` card cancels the card's own preview through the owner-scoped G4 cancel
(`scene_chat.cancel`). In a chat that carries a `read_only` rule, the cancel is a write and is refused, so the cancel
raises (logged) and the preview stays `ready` until its TTL ends. After a reload the Site 3D companion's Resume line
offers a mapping the user just declined, the state issue 11 set out to remove.

## What should happen

Decide whether a cancel of the user's own pending preview is a write the `read_only` rule governs. Options:

- (a) the Deny's cancel is exempt from the `read_only` rule, as it only ends a preview the same chat made;
- (b) keep it refused, and Resume leaves out a preview whose card the chat denied (the preview's own status is not
  the single truth then, so a persisted "denied" record is needed);
- (c) refuse to prepare in a `read_only` chat at all, so there is no preview to cancel.

## Acceptance

- A test denies a `site_scene_apply` card in a `read_only` chat and asserts the chosen state (the preview ends, or
  Resume offers nothing for it).
- The issue 11 and 13 guarantees still hold outside `read_only`.

Reviewer: GK B.
