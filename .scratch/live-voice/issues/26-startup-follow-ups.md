<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Small startup follow-ups from the reviews of #3087 and #3089

Status: needs-triage
Type: task

None of these blocks a PR. All were found by reading the code.

1. **Misplaced decorator.** In `main.py`, `@asynccontextmanager` sits on
   `_load_skills_at_startup` instead of on `lifespan`. Both work today only by accident:
   the plain function runs when the wrapper is created, and FastAPI wraps the bare
   generator itself. Move the line. (Gatekeeper, #3089)
2. **One damaged conversation file ends the speech sweep.** `live_speech.sweep_at_boot`
   skips files that are not valid JSON, but a file that is valid JSON and not an object
   raises, and the sessions after it keep their reservations. Skip that file too.
   (Security, #3089)
3. **A restart within 90 seconds of a crash** leaves the dead server's speech session
   unsettled, because its lease still counts and the sweep runs once per start. With one
   server per store (#3087), a lease of another process can only belong to a dead one.
   server per store (#3087), a lease of another process can only belong to a dead one.
