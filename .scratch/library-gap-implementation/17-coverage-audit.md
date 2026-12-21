<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-17 coverage audit (baseline master `ec743a0b`)

One row per admitted collection. B = `pypsa-gui/backend`, F = `pypsa-gui/frontend/src`.

| Collection | Home (Guided/Expert) | Chat read / apply / approval | Version and source labels | Completion warning | Unavailable-field behaviour |
|---|---|---|---|---|---|
| Tariff, contract, connection agreement (items) | `TariffBuilder`, `ContractsEditor`, `SaveToLibrary`, `LibraryUpdateNotice` (F/pages/results/investment) | `list_library_items`, `get_library_item` (read); `put_library_item`, `attach_tariff` (write, `harness/library_item_readback.py`) | ref `{kind,id,version,hash}`; common items pinned in `services/library/common.py` | update-available notice (SCU 05 L3) | refusal codes in manifest; org isolation tested |
| Series | `MarketPackCard`, Library browser | `list_library_series`, `get_library_series` (read); `import_library_series` (write) | `SeriesMeta` source/vintage/provider/unit | none beyond meta | no currency/product/interval in meta (lives in semantics manifest) |
| Series semantics (LG-03) | route `POST /series/{name}/semantics` only | **no chat tool** | manifest products | n/a | n/a |
| EU DEA cost references | `ReferenceApplyDrawer` (Expert via `AssetFields`, Library browser) | `list/get_library_reference`, `preview_library_reference` (read), `apply_library_reference` (edit card, digest, confirmations) | publisher, licence, attribution, `reference_hash`, `source_hash`, money year | confirmations dc_ac / grid_connection / money_year | `reference_target_unsupported`, `lifecycle_unavailable`, `not_stated` |
| Battery and electrolyser lifecycle | Library browser (display only) | get only; apply refused | `source_release`, hashes | money_note | `battery_unavailable`, `lifecycle_unavailable` |
| Defaults packs | pack stamp `<id>@<version>#<hash16>` | via references | stamp | n/a | regional pack refusals tested |

## Proven gaps (tests, not new tools)

- LG-17-02: no library-specific deny/cancel test; no chat vs HTTP agreement test.
- LG-17-03: stale digest tested; no test of project/owner switch or local edit after preview via chat.
- LG-17-04: no test that missing evidence is stated and no value invented.
- LG-17-05: no library-specific discovery test.

## Out of scope here (scope amendment if wanted)

No chat tool for series semantics or `library_updates`; reference apply covers Generator and Link only.
