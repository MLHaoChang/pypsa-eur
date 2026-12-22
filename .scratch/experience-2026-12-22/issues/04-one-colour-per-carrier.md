# One colour per carrier in every chart

Status: needs-triage
Size: M
Changes an owner decision: No recorded owner decision. It changes the grey-series rule in the `energyFlows.ts` comment, and follows "a carrier colour has one token" (#1336).

## What was seen

The energy-flow diagram is grey, while the charts under it colour the same carriers. On Dispatch, load is amber in the duration curve, a black dashed line in the stack and red in its own chart; gas and grid import share one grey "Thermal" chart.

## What it should do

- [ ] The flow diagram uses `carrierColour()` and keeps each source's colour through to the load.
- [ ] Load has one colour on Dispatch, Energy flow and Load shape; red stays for losses, shortfall and the active item.
- [ ] A test pins every results chart to the carrier tokens.
- [ ] Exports, reports and dark theme match.
- [ ] Every chart caption that names a colour or line style is reworded to match the new colours, and stays theme-neutral (rule (bw), #2910). Examples today: "dashed line = total consumption" on the dispatch stack, "darker blue = more H₂ produced" on the hydrogen heatmap.
- [ ] Names stay on the nodes, so colour is never the only cue.

## Notes

The Losses band is red in the flow diagram but not in the demand chart below it; settle that here too.

## Shots

![04-colour-h2-dark-before](../shots/04-colour-h2-dark-before.small.png)
![04-colour-h2-dark-after](../shots/04-colour-h2-dark-after.small.png)
![04-colour-dc-before](../shots/04-colour-dc-before.small.png)
![04-colour-dc-after](../shots/04-colour-dc-after.small.png)
