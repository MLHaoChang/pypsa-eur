# Shared walk 16: A second tab on the same project keeps showing old values

Status: needs-triage
Severity: minor
Area: shared layer (e2e-2026-12-22)

## What happens

Edit in tab 1; tab 2 still shows 3 MW after 23 s and a focus event while the API has 4. No notice.

## Where

Refetch on focus or on a network revision change.

## Evidence

Browser, both modes. Same user, one login.
