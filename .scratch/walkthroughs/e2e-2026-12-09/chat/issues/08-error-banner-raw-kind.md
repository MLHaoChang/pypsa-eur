# Chat error banner falls back to the raw snake_case kind

Status: needs-triage (rechecked 2026-12-22: still present (read in code))
Severity: polish
Area: chat (walkthrough e2e-2026-12-09)

## What

Step 5. A stream error whose kind is not in KIND_COPY (e.g. project_view_only) shows the id as the title. Real viewers meet it as a tool line today, so this is a safety net only.

## Suggested fix

Fallback title 'The assistant could not finish' with the id in a Details line.
