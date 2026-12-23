<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01 · Saving the campus file does not check what it was read from

Status: needs-triage

Found in the review of #3167. A campus text that was read before an island edit and saved after it undoes that edit, and nothing says so. `save_campus` in `services/campus_electrical_service.py` takes the whole text and has no way to know which version it started from.

**Fix, for the builder.** Let the save carry what the text was read from, as the island settings do with `base`. When the file has changed since, refuse the save and name what differs. The chat card's save needs the same check.
