# Shared walk 21: Weather cutouts are opened outside the process-wide netCDF lock

Status: done (#3122); the cells a profile needs are read and the file closed under the lock
Severity: medium
Area: shared layer (e2e-2026-12-22)

## What happens

A profile job on the queue worker opens a cutout while another request may read or write a network. Unlocked netCDF work in two threads crashed the API elsewhere (critical row in the README).

## Where

`atlite.Cutout` in `services/profile_gen/atlite_source.py` (`generate_frame`) and `cutout_cache.py`. Holding the lock for the whole computation would stall every save, so only the reads should take it. `cutout_digest.cutout_record` is fixed in #3055.

## Evidence

Found by reading in the reviews of #3055. Not reproduced.
