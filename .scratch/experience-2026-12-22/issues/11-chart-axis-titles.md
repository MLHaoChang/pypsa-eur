# Axis titles clear of the legend, unit once

Status: needs-triage
Size: S
Changes an owner decision: No.

## What was seen

The axis title prints on or against the legend's last line on Dispatch, Energy flow and Load shape. The duration curve repeats "MW" on every tick, sometimes wrapped to two lines.

## What it should do

- [ ] The shared chart frame reserves a line for the axis title.
- [ ] Ticks carry numbers only.
- [ ] Checked with one-line and two-line legends in both themes.

## Notes

One fix in the chart kit, not per chart.

## Shots

![01-expert-summary-dc-after](../shots/01-expert-summary-dc-after.small.png)
![03-header-before](../shots/03-header-before.small.png)
