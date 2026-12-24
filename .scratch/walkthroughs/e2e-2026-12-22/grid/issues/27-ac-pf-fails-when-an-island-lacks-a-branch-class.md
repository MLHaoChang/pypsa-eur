# The AC power flow stops with KeyError 'Transformer' when an island has no active one

Status: fixed (claude/ac-pf-unlike-islands)
Severity: major
Review: GK B
Area: grid (e2e walkthrough 2026-12-22)

## Evidence

script, 2026-12-22, on PyPSA 1.1.2 alone: buses a-b joined by a line, buses c-d by a transformer, a generator on a and on c. `n.pf()` raises `KeyError: 'Transformer'`. Found by GK B in the review of #3073.

## What is wrong

`n.pf()` fails when an island has no active branch of a class (Line or Transformer) that the network does contain. No part needs to be switched off, but switching off an island's only transformer also causes it. The error stops the whole AC stage and names no island. The fix of issue 02 does not cover this.

## Fix

Give PyPSA an empty block for the missing class in `run_pf`, or refuse with a message that names the island.
