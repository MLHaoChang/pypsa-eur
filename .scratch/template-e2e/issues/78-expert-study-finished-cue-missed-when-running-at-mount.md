<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 78 Expert: no "Study finished" cue when the study was already running at mount

Status: ready-for-agent
Model: claude-sonnet-5-5
Review: UX
Blocked by: none
Size: S
Source: found while shooting #44 (PR #2624).

## What

In `EhReferenceDesignPanel.tsx` the finished-cue effect (`[studyStatus]`) records `running`, then the `[currentProject]` effect, which runs on mount right after it, resets `prevStudyStatus` to null. A study that is already running when the panel mounts (reload, tab switch, opening Results mid-run) therefore never shows "Study finished · View report ›" when it ends. Only a run started while the panel is mounted does.

## Wanted

Show the cue for a run that finished while the panel is mounted, whether or not it was already running at mount. Reset the ref on a project change only, not on first mount. Add a test that mounts on a running study, then sets it done.
