# Shared walk 22: An edit made while someone else opens the project can be lost

Status: needs-triage
Severity: minor
Area: shared layer (e2e-2026-12-22)

## What happens

Opening a shared project saves the holder's unsaved edits, then reads the disk copy. An edit made, or a solve or study started, between the two is dropped. A network emptied of every bus is not saved at all, so that edit is dropped too.

## Where

`routers/projects.py` `load_project`: the checks run once, before the disk read. `services/pypsa_service.py` `_save_evicted_ctx` answers True for an empty network.

## Evidence

The second-pass review of #3055 reproduced the edit case by editing right after the save. The rest is by reading.
