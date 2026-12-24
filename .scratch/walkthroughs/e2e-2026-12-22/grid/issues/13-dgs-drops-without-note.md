# The DGS drops earthing transformers and ignores open line and transformer switches without a note

Status: needs-triage
Severity: minor
Review: GK A
Area: grid (e2e walkthrough 2026-12-22)

## Evidence

subagent, script in `repro/exports/`; not re-run by the walking session

## What is wrong

An earthing transformer is absent from the .dgs while `notes` and `not_written` are empty. Open `l`/`t` switches are ignored as in the RAW (RAW side is being fixed elsewhere). By reading only: vector group and zero-sequence line data are missing too. Next to 01q (bus-bus switches).

## Fix

Name each in `notes`, or write it.
