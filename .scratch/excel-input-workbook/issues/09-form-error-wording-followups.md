# Validation refusals still show a repr and a key prefix

Status: needs-triage
Model: claude-sonnet-5-5
Review: UX
Blocked by: none
Size: S

Follow-ups from #2262 (UX 38).

- `pypsa-gui/backend/services/network_bulk.py` (the outage-rate and finite-input refusals) print `{value!r}`; drop the repr as the MTTR refusal now does.
- `formatApiDetail` (`pypsa-gui/frontend/src/api/client.ts`) prefixes every validation message with its loc key (`mttr_hours: …`), which breaks the field-label rule (#1424) for all fields. Drop the prefix when the message already names its field, or map the key to the label.
