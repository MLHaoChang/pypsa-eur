# Three ways to plan years

Source base commit `2d2dd9cac88aa1beffb95b0a6ff9c63688037d8f`.

Machine and solver: {"architecture": "x86_64", "cores": 5, "highspy": "1.16.1", "linopy": "0.8.0", "memory_mib": 18007, "pypsa": "1.1.2"}

Look-ahead sample count uses `lf_k_periods` with 168-hour periods.
Sizes use MW or MWh for stores and MVA for passive branches, on the model's carrier basis.

| Template | Way | Weeks | Time base | Disabled field | Status | Wall s | Build s | Solve s | Peak MiB | Cost EUR | Sized assets by year | Missed MWh by year | Cost change % | Largest size change |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| eh_datacenter_staged | full | — | week | — | optimal | 19.595 | 3.964 | 0.992 | 437.0 | 630881504.4514813 | {"2027": {"Generator/genset_new_2027": 3.3333333333333335, "Generator/genset_new_2030": 0.0, "Generator/genset_new_2035": 0.0, "StorageUnit/bess_new_2027": -0.0, "StorageUnit/bess_new_2030": 0.0, "StorageUnit/bess_new_2035": 0.0, "StorageUnit/bess_smoothing_new": -0.0}, "2030": {"Generator/genset_new_2027": 3.3333333333333335, "Generator/genset_new_2030": 0.7542217324878586, "Generator/genset_new_2035": 0.0, "StorageUnit/bess_new_2027": -0.0, "StorageUnit/bess_new_2030": -0.0, "StorageUnit/bess_new_2035": 0.0, "StorageUnit/bess_smoothing_new": -0.0}, "2035": {"Generator/genset_new_2027": 3.3333333333333335, "Generator/genset_new_2030": 0.7542217324878586, "Generator/genset_new_2035": 17.043777532910603, "StorageUnit/bess_new_2027": -0.0, "StorageUnit/bess_new_2030": -0.0, "StorageUnit/bess_new_2035": -0.0, "StorageUnit/bess_smoothing_new": -0.0}} | {"2027": 0.0, "2030": 0.0, "2035": 0.0} | 0.0 | {"asset": "Generator/genset_new_2027", "percent": 0.0, "year": "2027"} |
| eh_datacenter_staged | stage | — | week | — | error: island_refused: island constraints run on the plain solve only; myopic foresight mixes representative future snapshots into the period | 4.732 | 0.0 | 0.0 | 346.2 | — | — | — | — | — |
| eh_datacenter_staged | ahead | 4 | week | — | error: island_refused: island constraints run on the plain solve only; myopic foresight mixes representative future snapshots into the period | 3.333 | 0.0 | 0.0 | 345.9 | — | — | — | — | — |
| eh_datacenter_staged | ahead | 8 | week | — | error: island_refused: island constraints run on the plain solve only; myopic foresight mixes representative future snapshots into the period | 3.553 | 0.0 | 0.0 | 345.7 | — | — | — | — | — |
| eh_datacenter_staged | ahead | 12 | week | — | error: island_refused: island constraints run on the plain solve only; myopic foresight mixes representative future snapshots into the period | 3.467 | 0.0 | 0.0 | 346.4 | — | — | — | — | — |

The fastest measured cell was eh_datacenter_staged with full.
No alternative had a comparable full-horizon cost.
The refused settings and their issue codes are listed in the status column.
Cells limited by time or memory, missing full-year inputs, and non-optimal solves have no comparison.
Next, repeat matched viable cells on full hourly input before choosing a default.
