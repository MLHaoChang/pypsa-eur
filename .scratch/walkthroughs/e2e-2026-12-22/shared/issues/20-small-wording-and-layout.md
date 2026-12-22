# Shared walk 20: Small wording and layout findings

Status: needs-triage
Severity: polish
Area: shared layer (e2e-2026-12-22)

## What happens

- (Fixed in #3055) Duplicate first warns that the open project's edits "will be discarded" until that project is picked as the source.
- Guided chat shows Python errors ("missing 1 required positional argument").
- The "+" dialog turned "UI-blank" into "ui_blank" without saying so.
- With 8 generated reports, all 8 are pre-ticked on every message and Send shrinks the message box to about 100 px.

## Where

`NewProjectWizard.tsx`, `ChatPanel.tsx`.

## Evidence

Browser.
