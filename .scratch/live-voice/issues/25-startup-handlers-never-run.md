<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# The two `on_event("startup")` handlers in main.py never run

Status: claimed; partly done (#3089), checked 2026-12-30; left: A server restarted within 90 seconds of a crash still leaves the dead server's speech session holding its reservation.
Type: task

## What is wrong

`main.py` creates the app with `FastAPI(lifespan=lifespan)` and also registers
`_speech_boot_sweep` and `_chatbot_startup_check` with `@app.on_event("startup")`.
FastAPI runs `on_startup` handlers only from its default lifespan. An app with its
own lifespan never calls them.

Confirmed on 2026-12-22 with the real `main.app` served by uvicorn, on the locked
versions (FastAPI 0.139.2, Starlette 1.3.1) and on FastAPI 0.168.4 / Starlette 1.11.2:
both handlers are in `app.router.on_startup`, `/api/health` answers 200, and neither
handler was called.

## What it breaks

- **Speech cannot start on a server that has it enabled.** `_speech_boot_sweep` is
  the only non-test caller of `live_speech.configure_transport`, so the LiveKit
  transport stays unset and starting speech answers 503 `speech_not_configured`.
- **Speech sessions of a crashed server are not settled at boot**, so they keep
  their budget reservations until something else settles them.
- The log line that says whether `ANTHROPIC_API_KEY` is set never appears.

`tests/test_live_voice_probe_gate_lv01.py` calls `main._speech_boot_sweep()` directly,
so it passes although the server never does.

## Proposed fix

Call both functions from `lifespan`, before its `yield`, and drop the two decorators.
Put the speech sweep after `PyPSAService.initialize()` and the solve-queue
reconciliation; it runs on its own thread. Wrap it so that it cannot fail the boot,
like its neighbours.

Test first: start the real app through its lifespan and assert that both ran, and that
`live_speech._TRANSPORT` is a `LiveKitTransport` when speech is enabled. A second test
asserts that `app.router.on_startup` and `on_shutdown` are empty, so that a new
`on_event` handler fails CI instead of being ignored.

Risk: with speech enabled, code that has not run in a real server so far starts to run
at boot (the sweep writes settled sessions; the transport reaches LiveKit).
Reviewers: gatekeeper (harness), Security.

## Comments

2026-12-22: the coordinator chose this fix, as its own PR. Two things changed while building it:

- The sweep runs on a thread while the server already answers, so it could close a
  session this server had just opened. It now leaves those alone.
- With speech off, the sweep does not start either, so nothing changes there.

Still open: a server that restarts within 90 seconds of a crash finds the dead server's
lease still running, takes the thread for another live server's and leaves the session.
The sweep runs once per start, so that session keeps its reservation.
