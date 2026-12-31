# Checklist for the redrawn design (31 December 2026)

Every line is checked on the new pages by a reader who did not draw them: **G** Guided reader, **E** Expert reader (`../personas.md`). Result per line: yes, partly, no, with the page. Open lines go back to the drawing; the owner gets the design when no line that misleads or blocks is open, with the list of the rest.

## The owner's remarks

| # | Remark | Must be true on the pages | Reader |
|---|---|---|---|
| O1 | Load per year can't be set; type sizes | Years, loads and growth are one step; every year's load can be typed and dragged; the figure is the large text, the year is not | G E |
| O2 | Growth as a picture per energy carrier | Chart per carrier, one unit each, same years; carriers never added | G |
| O3 | 100 MW must be split | Total and parts (IT, cooling, auxiliary, others) always agree; lock per part; same figures on every page | G E |
| O4 | Busbars in Guided | Add busbar, choose the busbar of a unit, two units on two busbars, second feed; missing voltage level proposed (Add, Change, Not now); "Set up the network for me" with three choices | G E |
| O5 | "60 % must never fail" of what? | Set per load in MW, one sentence with figures, cooling follows IT, order of switching off by dragging; no share without its base anywhere | G E |
| O6 | Why must I enter this? | "Why?" on every input, what happens if left, ask the assistant about this field; racks and GPUs only as a helper for MW; count of values needed | G |
| O7 | Steps in growth | "Stays, then jumps" per interval; 100 MW until the end of 2029, 150 MW from 2030, drawn and in words | G |
| O8 | Load over time | Curve is the page and changes at once; example, time blocks (typed and dragged), upload day/week/month/year, template to download; special times (training, maintenance); same shape at 100, 200, 500 MW; "shift" gone | G E |
| O9 | Two personas | Guided is led; Expert is free; one place per input and action in each mode | G E |
| O10 | Earlier remarks still hold | Four views in step, click shows and edits parameters, area with margin, assistant with the dot figure everywhere, name GridSpine, simple look, realistic pictures | G E |
| O11 | Pictures for inputs with many values, changing at once (VISUAL-INPUT-1) | See the table below; single values have no chart; an input redraws its picture without a calculation; what needs a calculation is marked out of date instead | G E |

## The readers' findings

- **G first report, 21 findings:** 1 goal reached but does not fit; 2 cold as electricity; 3 racks against IT load, cooling in five places; 4 "always needed 40 %"; 5 cost falls with a stricter goal; 6 carbon-free share; 7 agreed grid power in four places; 8 limit never set, dead end; 9 72 h against 48 h; 10 assumed values miscounted, "Yours" never typed; 11 goal for which load; 12 99.999 % "Yours"; 13 money words; 14 price growth and grid fee twice; 15 "Margin 10 %"; 16 solar area not counted; 17 failures per unit; 18 test cases without result; 19 scenario name; 20 Expert values that differ; 21 invented "usual range". Flow: one place for losing a unit; bare years explained; back to template; words of another template.
- **G second report, 13 findings:** missed goal lowered in one click; empty site; read values with a choice; failed calculation with buttons that act; monthly values; phone result; library link; one upload; "I checked this"; what Stop does; settings for new projects; plain words; advice of another template. Plus: values never asked in Guided stand behind one line with their count.
- **E report, 15 findings and 8 smaller ones:** one set of calculation switches; one table of failure cases; assumed values counted; failures in one place; battery price used; editable connections; line properties; nothing Guided only; undo for every input; editable tables for many units; library copies all values; one load list; links from result to input; cost rises with the goal; named yearly rows; smaller duplicates (expensive hours, solar tilt, weather, stage weight, connection size, shared connection, transformer voltages, fuel hours).
- **E structure:** section Goals, section Scenarios, studies run alone, table "Values used".

## Five expert jobs, repeated by clicking

Site from nothing with four voltage levels and an A and B feed; one transformer type for all units; load flow and N-1 only; reliability first for one load and cost first for the rest, compared in two scenarios; the value used behind a result. Count of places and of values typed twice, before and after.

## Five guided jobs, by clicking

Data centre from start to result with 100 MW in 2027 and 150 MW from 2030; a training run in March; own meter file for one load; a second busbar for the cooling; a missed goal, understood and solved.

## Where a picture belongs (VISUAL-INPUT-1)

One test: does the input or result hold many values that a person would have to put together in their head? Then a picture; otherwise the number alone.

| Input | Picture | Where | Changes at once |
|---|---|---|---|
| Load growth | Curve per energy carrier and year, points can be dragged | on the page | yes |
| Load over the day, week, year | Curve, blocks can be dragged | on the page | yes |
| Split of the site's load | One bar with its parts | on the page | yes |
| Gas, power, CO2 and other prices | Curve over the years with low and high band, and hours of a day | main price on the page, others by button | yes |
| Cost of a technology | Curve over the planning years, with the years in which the plan buys | by button "Over the years" on the unit and in the library | yes |
| Ageing of battery, solar, electrolyser | Capacity left over the years, with replacement | same button, second tab | yes |
| Solar and wind | Day by month, yearly output | by button | yes |
| Outages and maintenance | Strip over the year | by button | yes |
| Network | Diagram | on the page | the drawing yes; loading only after a calculation |
| Site area | Site plan with space used | on the page | yes |
| Results | Charts per section | on the page | out of date mark until calculated again |
| Single values (voltage, efficiency, interest rate, life) | none | | |

Rules: at most one large picture per page; same colour per energy carrier everywhere; the number stays editable beside its picture, and changing either changes both; every picture is drawn from the data, never stored; a picture has a table behind it.
