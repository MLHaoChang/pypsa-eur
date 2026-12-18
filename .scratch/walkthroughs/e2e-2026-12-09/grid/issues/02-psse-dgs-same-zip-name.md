# The PSS/E and the PowerFactory download for the same hour save as the same file name

Status: ready-for-agent
Severity: polish
Area: grid (e2e walkthrough 2026-12-09)

## What I saw

Both 'Download PSS/E case' and 'Download PowerFactory case' for hour 0 saved `GRIDWALK-DC_p2030_h0.zip` (21 kB and 2.6 kB). A user who takes both gets one file overwritten, or `(1)` appended by the browser.

## Why it matters

The two zips hold different things and go to different tools; the name does not say which is which.

## Suggested fix

Fix small: save as `<bundle>_psse.zip` and `<bundle>_powerfactory.zip` (`saveZip` in CampusElectricalPanel.tsx), with a test of the `download` attribute.
