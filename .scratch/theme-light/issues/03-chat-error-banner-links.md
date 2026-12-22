<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 03: "Try again" in the chat error banner is hard to read in light mode

Status: ready-for-agent
Type: bug
Source: UX review of PR #3093

## Finding

In the chat panel's error banner (`ErrorBanner` in `ChatPanel.tsx`), "Try again", "Open settings" and "Start new chat" use `text-rose-300`. In light mode that is pale pink on a pink ground. "Dismiss" beside them is clear.

## Done when

- The three buttons use the ink underlined link style there.
- They read clearly in light and in dark mode, with a shot of each, reviewed by UX.
