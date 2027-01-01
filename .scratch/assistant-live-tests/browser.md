<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Assistant checks in Chromium

Run from `pypsa-gui/frontend` after building the app. The script starts the existing authenticated browser fixture with fresh storage and creates projects from the shipped Three bus and IEEE 14 bus templates. It runs the test in Guided and Expert with light and dark selected. It needs the backend test environment, Playwright and Chromium. Set `PYPSA_COMPOSER_PYTHON`, `PLAYWRIGHT_MODULE_PATH` or `CHROMIUM_BIN` when those tools are installed outside the checkout.

```sh
npm run build
node scripts/assistant-live.mjs
```

The browser uses only the fixture origin. The fixture starts with no configured model and strips provider credentials from its backend environment. The test adds an OpenAI-compatible profile pointing at its own loopback stub, exercises the key rejection and connection test, then selects that profile. The stub receives only synthetic keys generated for that run. Provider configuration in the browser is through Settings. The project and chat routes, tool dispatch, edit decisions and readback run in the app.

- Read the bus count from the app and compare it with the assistant answer and the template's count.
- Deny an edit and check that the app's discount rate still equals the value before the card. Approve a different edit and check the new rate. Both checks also read the rate while the card is pending.
- Reload to check the answer in chat history, open a second project and check that the first answer stays with its project.
- Stop a response after its first words, ask again and check recovery. Exercise the missing-key, rate-limit and interrupted-upstream states.

The run prints a private temporary artifact directory containing screenshots and `results.json`. The report records elapsed milliseconds from Send to the first displayed words and the completed answer. The script checks the synthetic keys against URLs, console and page content before writing screenshots. It also checks the native key-save and connection-test response bodies. The profile-list and activation response bodies have separate coverage requirements. It removes temporary app storage, credentials and project files when it exits. Keep the artifacts in the private evidence channel.

The loopback runner takes no endpoint override and makes no paid model calls. The provider-independent scenarios are in `pypsa-gui/backend/tools/assistant_live/codex-b.json`. Real-model coverage needs the shared runner's approved spend gate and a separate authorized run.
