# 06: The sizing's 7 % is before tax, the finance step's 7 % is after tax

Status: ready-for-agent; partly done (#3405), checked 2026-12-30; left: The note that sizing works before tax appears only on the investment case screen, not beside the after-tax figures in the Hub design plant card, the written report or the spreadsheet.

Found while explaining the table of REAL-RATE-1 (issue 01). The sizing knows no tax: it buys an asset when its savings return 7 % (4.90 % real) before tax. The finance step takes about 30 % of the profit as tax (corporate and trade tax), writes the asset off over its tax life, and still asks for 7 %. An asset that just pays in the sizing therefore loses a little after tax.

Largest effect in the staged hydrogen hub: EUR 57 m more investment raises the NPV before tax by EUR 2.95 m and lowers it after tax by EUR 2.68 m.

This is not an error in either step: before-tax costs in sizing are the usual way, and a project's rate can be stated before or after tax. What is missing is a place that says so, or a before-tax rate for the sizing.

GK finance (3), 22 December: no error, option 1. Not an owner question unless they want a before-tax rate.

## Options

1. Say beside the result that the sizing counts before tax and the finance step after tax.
2. A separate before-tax rate for the sizing, worked out from the after-tax rate, the tax rate and the write-off. More inputs, and every size moves.
