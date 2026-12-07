# DC 03 before/after (fc_table.py, head 51eabbf; run from pypsa-gui/backend with the test env vars)

| template | fuel cell | fuel price | status | objective (MEUR) | fuel cell built (MW) | CO2 (t) |
|---|---|---|---|---|---|---|
| eh_datacenter | off (default) | template | ok | 32.7405 | 0.00 | 137,038.9 |
| eh_datacenter | sofc | template | ok | 32.7405 | 0.00 | 137,038.9 |
| eh_datacenter | pem | template | ok | 32.7405 | 0.00 | 137,038.9 |
| eh_datacenter | sofc | x0.1 | ok | 28.0817 | 20.00 | 128,927.8 |
| eh_datacenter | pem | x0.1 | ok | 27.7621 | 20.00 | 71,189.7 |
| eh_datacenter_staged | off (default) | template | ok | 58.3063 | 0.00 | 1,322,994.9 |
| eh_datacenter_staged | sofc | template | ok | 58.3063 | 0.00 | 1,322,994.9 |
| eh_datacenter_staged | pem | template | ok | 58.3063 | 0.00 | 1,322,994.9 |
| eh_datacenter_staged | sofc | x0.1 | ok | 31.3111 | 36.20 | 1,712,729.3 |
| eh_datacenter_staged | pem | x0.1 | ok | 36.6966 | 43.59 | 4,929.6 |
