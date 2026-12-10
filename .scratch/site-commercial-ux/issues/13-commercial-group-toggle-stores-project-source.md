<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Toggling the Commercial group off then on stores scope source "project" instead of "preset"

Status: needs-triage
Review: UX
Size: S
Source: SCU backlog (coordinator)
Confidentiality: SAGC-1. Generic engineering only.

## What

Switch the Commercial group off and on again: the scope source is saved as `project`, not `preset`. The group looks the same but no longer follows the preset.

## Where

Site scope Commercial group toggle (frontend); find with `grep -rn "'preset'" pypsa-gui/frontend/src` near the scope toggle.

## Why it matters

A project then ignores later preset changes without the user having edited anything.
