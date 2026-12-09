# Real-model conversations could not be walked (no ANTHROPIC_API_KEY)

Status: needs-triage
Severity: major
Area: chat (walkthrough e2e-2026-12-09)

## What

All steps. Replies, tool choice, memory proposals, Guided flow steps and voice were driven through the stub only, which skips dispatch, guards and answer checks. Real-LLM behaviour is unwalked.

## Suggested fix

Owner to supply a key (KEY-1 probe key) for a follow-up walk, or accept the stub-only coverage.
