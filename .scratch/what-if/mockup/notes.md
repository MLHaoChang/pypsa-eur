<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# What-if mock-up

Open [index.html](index.html) in Chromium. The local example keeps the 4 h battery and 50 €/MWh gas price fixed. Try battery durations of 2, 6 and 8 h or gas prices of 35, 65 and 90 €/MWh. All estimates and results are illustrative.

- **Values and approval.** Guided adds **Also try…** beside each value. **What if?** adds the fixed base row, estimated time, drag and keyboard order, and a choice of one or two simultaneous cases before Calculate. Skip runs just the base case.
- **Expert.** The value menu and the scenario table offer lists, a from/to/step range and a two-value combination. They show the count before adding against the 24-scenario cap. Ranges skip the fixed base value.
- **Calculation and comparison.** The approved queue and shared comparison layouts (49, 65–66, 91–93) add priority changes for waiting cases and a **What matters most** view. It ranks the largest absolute change from the base per value group. Combined settings rank together. Example controls expose failure, undecided and outdated states. Only current completed cases contribute figures.
- **Assistant.** The right-hand composer reuses the scenario review with a single approval. An abandoned proposal preserves the working list and last comparison. The example is in memory for the current tab.

## Browser evidence

The exact base returned 404 for the new entry point. Both themes passed the Chromium workflow at 1280 × 960. [Screenshots](shots/) cover the entry, approval, queue, comparison, Expert and assistant paths. The recovery test checks that completion unlocks calculation from the assistant approval, manual review and values pages while preserving the proposal, order and focus. The fixed-base and extra-unapproved-case mutations fail their corresponding assertions.

With Playwright available to Node and Chromium installed, serve this directory with `python -m http.server 8196 --bind 127.0.0.1` and run:

```sh
sed -n '/^<script type="text\/plain" id="browser-regression">$/,/^<\/script>$/ { /^</d; p; }' index.html |
  node - http://127.0.0.1:8196/index.html
```

Set `CHROMIUM_EXECUTABLE` for a different browser path, `MUTANT=base` or `MUTANT=approval` for a fail check, or `SHOTS=shots` to regenerate the thumbnails (Python with Pillow).
