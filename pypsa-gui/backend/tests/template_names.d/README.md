<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Template names in the engines

The lines of the engines (`services/` and `gridspine/`) that name a template or a data-centre word, one file per module. They are written by a command, never by hand:

```
cd pypsa-gui/backend && python -m smoke.template_names --write
```

The list may only shrink. An engine asks `services/site_facts.py` for a fact about the site instead of naming a template. A line that must be added needs a reason in the pull request. `smoke/template_names.py` says what counts.
