<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 15 A Deny on a scene card returns the generic `confirmation_denied`

Status: needs-triage
Type: task
Found by: issues 11 and 13 (after #2990 and #3003); `harness/confirm.py` (`"deny": {"error_kind": "confirmation_denied"}`)
Confidentiality: SAGC-1 and GC-TEXT-1. Generic engineering only.

## What happens

A Deny on a `site_scene_apply` card returns the generic `confirmation_denied` tool error, the same as any other
denied card. Since #2990 and #3003 the Deny also cancels the card's preview and, inside a plan, reopens the prepare
step or ends the plan with a typed reason. The model reads only "denied", so it cannot say that the preview was
cancelled, that a fresh one will be offered, or that the plan ended, and it may offer the same mapping again.

## What should happen

The Deny result for a scene card carries what happened in words the model can relay: the preview was cancelled (or
kept, if the cancel failed), and whether the plan reopened its prepare step or ended with a typed reason. Keep the
error kind `confirmation_denied` for the declined-class checks (`harness/goals.py` `_DECLINED`) and add the
detail as a field, not a new kind, unless GK B rules otherwise.

## Acceptance

- A test denies a scene card plain, inside a plan, and with a failed cancel, and asserts the detail each time.
- Other tools' denied results are byte-equal.
- Tool-error words follow the chat harness docs (`pypsa-gui/backend/harness/README.md`); no new error kind unless
  its manifest fragment is added.

Reviewer: GK B.
