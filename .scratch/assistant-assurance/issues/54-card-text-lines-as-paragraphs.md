<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Checked-answer text: its lines render as one paragraph

Status: ready-for-agent
Review: UX + GK B
Blocked by: none
Size: S
Type: task
From: UX (39)'s NOT OK on #2316 (AA 36), follow-up, not blocking.

## Problem

The checked answer's server text is one sentence group per line, joined with "\n". The chat renders it as Markdown, where a single newline is a soft break, so the scope line, the notes, every fact line and the disclosure all run together in one paragraph (shots in `.scratch/assistant-assurance/shots-36/`).

## Scope

Show each line of a checked answer as its own line or paragraph in the chat and the companion card, without changing the hashed text (`content_sha256` covers the text as built; the client verifies it before display). A rendering-side fix (treat the approved text's newlines as breaks) keeps stored answers valid; a server-side change to the joiner would need the stored-record replay check from AA 36 (G1). Shots in light and dark.
