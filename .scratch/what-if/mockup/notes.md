<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# What-if mock-up

Open [index.html](index.html) in Chromium. Follow **What may be built?**, **Prices and contracts**, then **What if?** for the example. It tries battery duration, gas price and battery investment one at a time and opens the comparison on annual cost. All estimates and results are illustrative.

- **Values and approval.** Guided places **Also try…** alongside six values on the equipment and price pages (39–40), with navigation above the page. **What if?** shows the fixed base first and lets you set the priority and how many cases run together. Skip runs just the base case.
- **Expert.** The value menu and **+ Value** on the Scenarios page (65) offer lists, a range and a two-value combination. The case matrix shows the fixed base, changes in bold and inherited values in gray. Numbers and units wrap inside their cells. The matrix follows scenario priority as you add cases in place, within the 24-scenario cap.
- **Calculation and comparison.** Page 91 supplies **What is different**, the dashed base line, and a comparison by goal and difference from the base case. **What matters most** ranks the largest absolute change among current results and shows the values tried. A single varied value prompts you to try a second. Combined settings rank together.
- **Assistant.** Try “What if gas costs 90?” or “try the battery from 2 to 8 in steps of 2”. The right panel contains the proposal, order and single approval (90); the result context follows page 51. Abandoning a proposal preserves the working list and last comparison.

## Browser evidence

The exact base returned 404 for the new entry point. Both themes passed the Chromium workflow at 1280 × 960. [Screenshots](shots/) cover the entry, approval, queue, comparison, Expert and assistant paths. The recovery test checks that completion unlocks calculation from the assistant approval, manual review and values pages while preserving the proposal, order and focus. The fixed-base and extra-unapproved-case mutations fail their corresponding assertions.

With Playwright available to Node and Chromium installed, serve this directory with `python -m http.server 8196 --bind 127.0.0.1` and run:

```sh
sed -n '/^<script type="text\/plain" id="browser-regression">$/,/^<\/script>$/ { /^</d; p; }' index.html |
  node - http://127.0.0.1:8196/index.html
```

Set `CHROMIUM_EXECUTABLE` for a different browser path, `MUTANT=base` or `MUTANT=approval` for a fail check, or `SHOTS=shots` to regenerate the thumbnails (Python with Pillow).
