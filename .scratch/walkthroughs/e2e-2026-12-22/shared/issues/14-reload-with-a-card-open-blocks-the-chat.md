# Shared walk 14: Reloading with a card open blocks the chat for about 5 minutes

Status: ready-for-agent
Severity: major
Area: shared layer (e2e-2026-12-22)

## What happens

Get a card, reload, send anything. The card and the question are gone and every send answers "A turn is already running". Over the API alone, sends were refused until 268 s and accepted at 309 s: the card's 300 s lifetime. A dropped slow answer does not do this.

## Where

`harness/confirm.py` / `session.wait_for_decision`: end the wait when the stream disconnects. Recheck with the `loop.py` change in this PR, which does not address it.

## Evidence

Browser, both modes, and API.
