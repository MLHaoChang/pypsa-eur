# First-run evidence

No real solves have been run at this checkpoint. The current worktree is based on
`2d2dd9cac88aa1beffb95b0a6ff9c63688037d8f`.

The isolated child built and saved `eh_datacenter` with 168 hourly snapshots.
Preflight passed with the shipped `profile_and_outage_modelled` warning for
rooftop PV. The probe stopped deliberately at the solve boundary.

| Template | Project | Preflight | Solve | Readback | Report | Checks |
| --- | --- | --- | --- | --- | --- | --- |
| `eh_datacenter` | ok | ok, warning | intentionally stopped | skipped | skipped | skipped |
| `eh_microgrid` | pending | pending | pending | pending | pending | pending |
| `eh_h2_hub` | pending | pending | pending | pending | pending | pending |

A second isolated datacenter probe substituted a synthetic solve and four
synthetic figures. The shipped report generator accepted the fixed provider's
response, the Word writer produced the document, and the deliverable check,
number audit, and four labeled cell comparisons passed. This exercised report
assembly and export without solver execution.
