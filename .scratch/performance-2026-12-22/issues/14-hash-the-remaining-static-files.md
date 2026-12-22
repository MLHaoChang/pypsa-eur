# Give the 3D models, fonts and sign-in picture content-based names

Status: needs-triage
Type: task

Issue 08 stops an update from pairing old scripts and styles with new pages. Files that keep their name across versions are left: the five models in `pypsa-gui/frontend/public/site3d/models/`, the fonts in `public/fonts/` and `public/img/login-bg.jpg`.

A window opened before an update can load the new version of one of these. For a model replaced under the same file name, the old code may draw it at the wrong scale until the window is reloaded, because `src/site3d/heroes.ts` holds each file's scale and bounds. For a font or the picture only the look is affected.

## What to do

- Move the models under `src/` and import their addresses, so the build puts a hash in each name. `heroLoader.tsx` already draws the plain shape when a model cannot be loaded.
- Keep the licence and README checks in `src/site3d/heroes.test.ts` working, and keep shipping the licence.
- Do the same for the fonts and the picture, or record why not: `index.html`, `spa.html` and `public/login.html` name them directly.

## Done when

- A window open across an update never receives a newer model.

Needs the UX reviewer. Size: S.

Source: the review of issue 08.
