# Shared walk 12: Operating cost is 2.749 M EUR in the report and 4.231 M EUR in the workbook

Status: ready-for-agent
Severity: minor
Area: shared layer (e2e-2026-12-22)

## What happens

Same solve. The workbook's Opex adds 1.481 M EUR of storage charging, so capex plus opex (4.955) does not equal its own total system cost (3.474). Each row has a note, but the label is the same.

## Where

Owner decision OPEX-ONE-1: the report and the workbook show one opex, without storage charging. Storage charging is shown on its own line.

## Evidence

Both files opened and read.
