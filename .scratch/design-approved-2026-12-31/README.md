# The approved design (31 December 2026, DESIGN-APPROVED-1)

The owner approved these 95 pages: "Approve design page and start implementation make sure we distribute also to codex where it fits". Before that the Guided, the Expert and the first-click reader each approved them.

- `pictures/NN.webp`: one picture per page. Build from these.
- `pages/Main.dc.html`: the source of every page (text, colours, sizes, behaviour, states). The other files in `pages/` only name the page they show. It needs the design tool to run; read it as text.
- `design-notes.md`: what was decided while drawing.
- Clickable version: the owner has the link; it is private.

Where a page and an older document (`design-rules.md`, `orders/`, `prototype-v2`) differ in look, words or steps, **the page here wins**. All figures are ONE made-up data set: never copy a figure into the app.

| Picture | Page | File |
|---|---|---|
| 01 | Choose an example | Main.dc.html |
| 02 | Your projects | Home.dc.html |
| 03 | How to begin | StartChoice.dc.html |
| 04 | From your own diagram | SiteRead.dc.html |
| 05 | 1 Place, data centre | DcPlace.dc.html |
| 06 | 2 Years and load, data centre | NeedsDataCentre.dc.html |
| 07 | 2 Years and load, IT load opened | LoadRow.dc.html |
| 08 | 2 Years and load, why and growth between two years | LoadWhy.dc.html |
| 09 | 3 Site and grid connection, data centre | DcSite.dc.html |
| 10 | 3 Site and grid connection, the missing part is proposed | SiteNetworkAuto.dc.html |
| 11 | 3 Site and grid connection, set up the network for me | SiteNetworkChoices.dc.html |
| 12 | 3 Site and grid connection, one busbar | SiteBusbar.dc.html |
| 13 | 4 Hour by hour, data centre | DcHours.dc.html |
| 14 | 4 Hour by hour, time blocks and a training run | DcHoursBlocks.dc.html |
| 15 | 4 Hour by hour, a file is recognised | DcHoursFile.dc.html |
| 16 | 4 Hour by hour, 2040 with a different curve | DcHoursLater.dc.html |
| 17 | 5 What may be built, data centre | DcEquipment.dc.html |
| 18 | 6 Prices and contracts, data centre | DcPrices.dc.html |
| 19 | A battery's cost over the years | UnitCostYears.dc.html |
| 20 | A battery's ageing | UnitAgeing.dc.html |
| 21 | 7 Reliability, data centre | DcReliability.dc.html |
| 22 | 8 Outages and maintenance, data centre | DcOutages.dc.html |
| 23 | 9 Technical limits, data centre | DcLimits.dc.html |
| 24 | 10 CO2, data centre | DcCO2.dc.html |
| 25 | 11 Money, data centre | DcMoney.dc.html |
| 26 | 12 Check, data centre | DcCheck.dc.html |
| 27 | Result, data centre | DcResult.dc.html |
| 28 | 1 Place, port | G01Place.dc.html |
| 29 | 2 Years and load, port | G02Years.dc.html |
| 30 | 2 Years and load, all kinds of energy | LoadAll.dc.html |
| 31 | 3 Site and grid connection, port | G02bSite.dc.html |
| 32 | 3 Site and grid connection, diagram | SiteDiagram.dc.html |
| 33 | 3 Site and grid connection, site plan while editing | SitePlan.dc.html |
| 34 | 3 Site and grid connection, map | SiteMap.dc.html |
| 35 | 3 Site in 2050, after the calculation | SiteThree.dc.html |
| 36 | 3 Build it myself | SiteBuild.dc.html |
| 37 | 4 Hour by hour, port | G05Profiles.dc.html |
| 38 | 4 Monthly values | MonthlyValues.dc.html |
| 39 | 5 What may be built, port | G06Equipment.dc.html |
| 40 | 6 Prices and contracts, port | G07Prices.dc.html |
| 41 | 7 Reliability, port | G08Reliability.dc.html |
| 42 | 8 Outages and maintenance, port | G09Outages.dc.html |
| 43 | 9 Technical limits, port | G10Limits.dc.html |
| 44 | 9 Grid code upload | GridCode.dc.html |
| 45 | 10 CO2, port | G11CO2.dc.html |
| 46 | 11 Money, port | G12Budget.dc.html |
| 47 | 12 Check, port | G13Check.dc.html |
| 48 | 12 Check with a missing and three unusual values | GuidedPreCheck.dc.html |
| 49 | Calculating | Calculating.dc.html |
| 50 | Calculation failed | Failed.dc.html |
| 51 | Result | ResultGuided.dc.html |
| 52 | Result, goal missed | ResultMissed.dc.html |
| 53 | Result, area exceeded within the margin | ResultArea.dc.html |
| 54 | Result out of date | OutOfDate.dc.html |
| 55 | Result, view only | ViewOnly.dc.html |
| 56 | Result on a phone | PhoneResult.dc.html |
| 57 | Expert, network | ExpertModel.dc.html |
| 58 | Expert, busbars and transformers in tables | ExpertNetwork.dc.html |
| 59 | Expert, years and load | ExpertLoad.dc.html |
| 60 | Expert, time series | ExpertSeries.dc.html |
| 61 | Expert, goals | ExpertGoals.dc.html |
| 62 | Expert, reliability | ExpertLimits.dc.html |
| 63 | Expert, check before calculating | ExpertStudies.dc.html |
| 64 | Expert, solver settings | ExpertSolver.dc.html |
| 65 | Expert, scenarios | ExpertScenarios.dc.html |
| 66 | Expert, scenarios calculated together | ExpertScenariosRunning.dc.html |
| 67 | Expert, results | ExpertResults.dc.html |
| 68 | Expert, results explorer | ExpertExplorer.dc.html |
| 69 | Expert, values used | ExpertValues.dc.html |
| 70 | Expert, in 3D after the calculation | Expert3D.dc.html |
| 71 | Expert, empty | ExpertEmpty.dc.html |
| 72 | Library | Library.dc.html |
| 73 | Library, search | LibrarySearch.dc.html |
| 74 | Library, equipment | LibraryShelf.dc.html |
| 75 | Library, equipment in Expert | LibraryExpert.dc.html |
| 76 | Library, opened from a unit | LibraryFromCard.dc.html |
| 77 | Library, one entry | LibraryEntry.dc.html |
| 78 | Library, all outlooks and sources | LibrarySources.dc.html |
| 79 | Library, own projection in Expert | LibraryOwn.dc.html |
| 80 | Library, an energy price over the years | LibraryPrice.dc.html |
| 81 | Library, a rule and its editions | LibraryRule.dc.html |
| 82 | Library, a transformer | LibraryTransformer.dc.html |
| 83 | Library, compare | LibraryCompare.dc.html |
| 84 | Library, a newer value | LibraryNewer.dc.html |
| 85 | Library, data quality | LibraryQuality.dc.html |
| 86 | Library, add your own | LibraryAdd.dc.html |
| 87 | Library with the assistant | LibraryAssistant.dc.html |
| 88 | Assistant about future prices | LibraryOutlook.dc.html |
| 89 | Where a value comes from | TemplateValues.dc.html |
| 90 | Assistant | Assistant.dc.html |
| 91 | Scenarios | Scenarios.dc.html |
| 92 | Scenarios, all calculated together | ScenariosRunning.dc.html |
| 93 | Low against high prices | PriceScenarios.dc.html |
| 94 | Fill from a file | BringIn.dc.html |
| 95 | Settings | Settings.dc.html |
