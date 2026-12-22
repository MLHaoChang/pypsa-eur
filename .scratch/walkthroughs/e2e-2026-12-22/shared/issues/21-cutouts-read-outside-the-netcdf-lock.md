# Shared walk 21: Weather cutouts are opened outside the process-wide netCDF lock

Status: needs-triage
Severity: medium
Area: shared layer (e2e-2026-12-22)

## What happens

A profile job on the queue worker opens a cutout while another request may read or write a network. Unlocked netCDF work in two threads crashed the API elsewhere (critical row in the README).

## Where

`services/profile_gen/cutout_digest.py` (`cutout_record`, called from `job.py`), and `atlite.Cutout` in `atlite_source.py` and `cutout_cache.py`.

## Evidence

Found by reading in the second-pass review of #3055. Not reproduced.
