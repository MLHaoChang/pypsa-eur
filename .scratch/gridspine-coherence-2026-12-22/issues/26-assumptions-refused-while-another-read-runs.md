<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 26 The assumptions summary is refused while another read holds the network's lock

Status: ready-for-agent
Size: S
Review: GK B
Source: screenshots of issue 04 slice 2, 2026-12-22: 409 in all three Expert pictures of the FMECA tab

## What

`GET /projects/{name}/study-chain/assumptions` tries the mutation lock twice, one try right after the other, and answers 409 `network_busy` when both fail. It means to notice a write, but the FMECA, common-cause and maintenance reads hold the same lock, so opening the FMECA tab in Expert can refuse it with no write in flight. The stage chain asks with `retry: false`, so its assumption counts stay missing until something fetches them again. No message is shown.

The staged FMECA (issue 04 slice 2) holds the lock longer than a flat one, about 0.15 s against 0.03 s on the test networks, which makes the refusal likelier.

## Fix and acceptance

- [ ] The route waits a short, bounded time for the lock, or tells a read from a write, before it answers 409
- [ ] Or the stage chain asks again after a `network_busy`
- [ ] Test: the summary is answered while another thread holds the lock for a read of 0.5 s

## Files

`pypsa-gui/backend/routers/study_chain.py` (`assumptions_payload`), `pypsa-gui/backend/services/study_chain/__init__.py` (`_quiet`), `pypsa-gui/frontend/src/components/studyChain/stageChain.tsx`
