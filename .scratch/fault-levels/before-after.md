# E2-13: before and after

Same solved project, same island hours, old and new code on the same campus. 22 December 2026.

## The nine templates

No template has a relay, so no relay verdict changes. No maximum changes. The island's grid strength (`island_scr`) and its flag change in no hour. Minimum fault current, in kA, every bus that moves by 0.0005 kA or more, all in the steady case:

| Template | Year | Bus | Minimum before | after | One source out, before | after |
|---|---|---|---|---|---|---|
| `eh_microgrid` | 2030 | MAINLAND | 1.298 | 1.250 | 1.298 | 1.250 |
| `eh_microgrid_staged` | 2027 | MAINLAND | 1.271 | 1.229 | 1.271 | 1.229 |
| `eh_microgrid_staged` | 2030 | MAINLAND | 1.383 | 1.319 | 1.383 | 1.319 |
| `eh_microgrid_staged` | 2030 | HOSPITAL | 4.892 | 4.891 | 4.892 | 4.891 |
| `eh_microgrid_staged` | 2035 | MAINLAND | 1.444 | 1.368 | 1.444 | 1.368 |
| `eh_microgrid_staged` | 2035 | HOSPITAL | 5.072 | 5.072 | 5.072 | 5.072 |
| `eh_datacenter_staged` | 2030 | GRID | 0.974 | 0.974 | 0.823 | 0.822 |
| `eh_datacenter_staged` | 2035 | GRID | 1.178 | 1.176 | 0.976 | 0.974 |

- `eh_datacenter`, `eh_h2_hub`, `eh_h2_hub_staged`: no change (gensets alone, or converters alone).
- `eh_ammonia_staged`, `eh_concentrator_staged`, `eh_ipp_hybrid`: no island data, so this check does not run.

## The finding's cases

Gensets of 12.5 MVA, a grid-forming battery, a relay on a 20 kV cable, instantaneous at 0.1 s:

| Case | Initial, before | after | At 0.1 s, before | after | Needed | Verdict before | after |
|---|---|---|---|---|---|---|---|
| 5 km, 4 gensets | 8.148 | 5.146 | 6.015 | 4.375 | - | - | - |
| 5 km, 2 gensets, 40 MVA battery | 5.344 | 4.388 | 4.278 | 3.609 | 3.75 | sees the fault | protection blind in island |
| 10 km, 2 gensets, 40 MVA battery | 4.733 | 3.260 | 3.954 | 2.874 | 3.00 | sees the fault | protection blind in island |
