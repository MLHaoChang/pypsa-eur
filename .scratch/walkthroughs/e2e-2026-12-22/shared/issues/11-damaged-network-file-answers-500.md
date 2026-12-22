# Shared walk 11: A project whose network file is damaged stays listed and answers 500 when opened

Status: needs-triage
Severity: minor
Area: shared layer (e2e-2026-12-22)

## What happens

After the crash fixed here, the half-written project was listed with 0 buses and no warning; opening it answered a bare 500 ("NetCDF: HDF error"). It could be deleted.

## Where

Write templates to a temporary file and rename; answer a typed error naming the project. Existing damaged projects still need the second part.

## Evidence

Seen live.
