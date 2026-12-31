# One colour per carrier in every chart

Status: done
Size: M
Changes an owner decision: No recorded owner decision. It changes the grey-series rule in the `energyFlows.ts` comment, and follows "a carrier colour has one token" (#1336).

## What was seen

The energy-flow diagram is grey, while the charts under it colour the same carriers. On Dispatch, load is amber in the duration curve, a black dashed line in the stack and red in its own chart; gas and grid import share one grey "Thermal" chart.

## What it should do

- [x] The flow diagram uses `carrierColour()` and keeps each source's colour through to the load.
- [x] Load has one colour on Dispatch, Energy flow and Load shape; red stays for losses, shortfall and the active item.
- [x] A test pins every results chart to the carrier tokens.
- [x] Exports, reports and dark theme match.
- [x] Every chart caption that names a colour or line style is reworded to match the new colours, and stays theme-neutral (rule (bw), #2910). Examples today: "dashed line = total consumption" on the dispatch stack, "darker blue = more H₂ produced" on the hydrogen heatmap.
- [x] Names stay on the nodes, so colour is never the only cue.

## Notes

The Losses band is red in the flow diagram but not in the demand chart below it; settle that here too.

## Outcome (2026-12-30)

Checked against master 6bab9e3d: nothing of this had been built. Done: the diagram, its Supply and Demand charts and Dispatch load use the carrier tokens; each source keeps its colour through to the load; Losses stays the accent red on both; Export is one blue-green, as on Load shape. Dispatch's grouped Thermal / Renewables / Storage charts stay grey: they are groups, not one carrier. No caption named a colour that changed.

## Shots

![04-colour-h2-dark-before](../shots/04-colour-h2-dark-before.small.png)
![04-colour-h2-dark-after](../shots/04-colour-h2-dark-after.small.png)
![04-colour-dc-before](../shots/04-colour-dc-before.small.png)
![04-colour-dc-after](../shots/04-colour-dc-after.small.png)

The dashed load line on the dispatch stack stays in the text colour: the load colour would be lost on the solar band.
