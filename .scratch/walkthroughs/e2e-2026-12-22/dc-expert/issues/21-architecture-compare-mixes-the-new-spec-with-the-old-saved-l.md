# Architecture Compare mixes the new spec with the old saved load

Status: needs-triage
Severity: major
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: code review (reproduced by script; not rechecked in the app)

## What happened

IT load 36 to 18 MW, not saved: 284.5 GWh of IT energy on 18 MW, and the solid-state option reads -4.8 M EUR instead of +2.65 M.

## Cause and suggested fix

`services/dc_architecture.py:905-1010`. 10 to 15 lines: refuse or flag. Repro: repro/rev-c/arch_mixed.py
