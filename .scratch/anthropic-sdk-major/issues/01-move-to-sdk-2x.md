<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01 — move to the Anthropic SDK 2.x on purpose, with the tests following

Status: needs-triage
Type: task

## What

#3169 holds `pypsa-gui/backend/requirements.txt` at `anthropic>=0.117.0,<1`. The limit stops an untested major version
from arriving by itself; it is not meant to stay. Move all four places to 2.x in one pull request:
`backend/requirements.txt`, `gui-requirements.txt` (`==0.117.0`), `pixi.toml` (`>=0.117.0`, no upper limit) and `pixi.lock`.

## Known so far (2.24.0, measured in #3169)

- The API key goes out as `Authorization: Bearer` instead of `x-api-key`. It is still one credential.
- 2.x sends API version `2026-10-21` (from 2.0.0), which refuses some request shapes. The assistant sends no sampling
  parameters.
- Since 1.0 the SDK uses `httpx2` instead of `httpx`.
- All backend tests that touch the SDK pass, except the two Anthropic cases of `test_workflow_provider_parity.py`,
  which check for the old header. With only that check changed they pass.

## Acceptance

- `test_workflow_provider_parity.py` checks the new header, and that exactly one credential goes out.
- The SDK's own 1.x and 2.x migration notes are checked against the callers: `harness/providers/`,
  `services/campus_grid_code_service.py`, `services/chat_tools.py` and `routers/local_settings.py`.
- One real turn, one key check from Settings and one document extraction work with a real key (tests use none).
- The desktop bundle contains `httpx2` and the assistant starts in it.
- Security reviews it, because the way the key is sent changes.
