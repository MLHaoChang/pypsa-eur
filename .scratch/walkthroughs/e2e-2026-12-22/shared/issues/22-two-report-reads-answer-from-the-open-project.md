# Shared walk 22: Two report reads answer from the open project under another project's name

Status: needs-triage
Severity: minor
Area: shared layer (e2e-2026-12-22)

## What happens

`GET /api/projects/{name}/reports/evidence_hash` and `GET /api/projects/{name}/report-variants` read the session's results even when `{name}` is not the open project. They store nothing and answer only the caller.

## Where

`routers/reports.py` and `routers/report_jobs.py`: the writing routes beside them call `_require_open`.

## Evidence

Found by the security and gatekeeper reviews of #3055.
