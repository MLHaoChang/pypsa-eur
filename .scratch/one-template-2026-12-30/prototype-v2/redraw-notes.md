# Redraw of the design pages, version 2

Folder to upload: `canvas/project` (64 pages, one app in `Main.dc.html`; every other page is a small import with its start state). Build: `go7.sh`. Tests: `fchk7.sh` (logic), `fchk7.sh pages` (browser, pictures), `fchk7.sh mouse` (click through). PDF: `pdf7.py`. Sources: `v7/`, site pictures: `site3d/main7.js`. Old sources: `before-redraw/`.

All figures are example data from one source (`v7/data.js`, `v7/proj.js`): 169 million €, 2.7 h in 2034, 80 %, 5 of 5, 17 assumed, 82 % of the area. Library history, outlooks and editions are invented for the mock, also where a real publisher or standard is named. The header says "example figures" on every project page.

## Pages

| Page | What changed |
|---|---|
| Main, Home | Empty project, single line diagram and description once each |
| StartChoice | New: example, own diagram or build it myself, asked once |
| SiteRead | Read values with "please check", same diagram style |
| G01Place, G02Years | Each input once; years only here |
| G02bSite | New heading, one row, large picture, card |
| SiteDiagram, SitePlan, SiteMap, SiteThree, SiteBuild | Four views of the same units, year slider; boundary only while editing |
| G03Needs, NeedsDataCentre | Load size only here; data centre variant new |
| G04Growth, G05Profiles, MonthlyValues | Growth and shape separate; period named; no doubled truck charging |
| G06Equipment | 3D pictures, area and margin, connection size |
| G07Prices | Projection for all prices, exceptions per value |
| G08Reliability | Goal, how long without grid; stricter goal "after the first calculation" |
| G09Outages, G10Limits, GridCode, G11CO2, G12Budget | One table for outages; main value and assumed count on closed rows |
| G13Check | One count, equal to the sum of the steps |
| Calculating, Failed | State pages, cause and one way out |
| ResultGuided | Headline, goal bar, three figures, site by year, energy flow, closed rows |
| ResultMissed, ResultArea, OutOfDate, ViewOnly, PhoneResult | New state pages |
| ExpertModel, Expert3D, ExpertSeries, ExpertLimits, ExpertStudies, ExpertResults | One control row, five groups, terms in brackets, no card beside properties |
| ExpertEmpty | New |
| Library, LibrarySearch, LibraryShelf, LibraryExpert, LibraryFromCard | Shelves, search, picture grid, dense table, opened from a unit |
| LibraryEntry, LibraryTransformer, LibrarySources, LibraryOwn, LibraryPrice, LibraryRule | One entry; prices over the years, outlooks by source, own projection, editions of a rule |
| LibraryCompare, LibraryNewer, LibraryQuality, LibraryAdd | Compare with crossover year, newer value, data quality, add your own |
| LibraryAssistant, LibraryOutlook, Assistant | Marks the value; old and new with Apply and No |
| TemplateValues | Where one value comes from |
| Scenarios, PriceScenarios, BringIn, Settings | Low against high prices compared |

## Different from the brief

- The site picture stands below the headline and goal bar, over the full width, not beside them: beside them it was too small.
- Only the port has real 3D, map and site plan pictures by year. Other examples show their picture in 3D and simple outlines in map and plan.
- The 3D view is a picture with clickable units. It cannot be turned, and units cannot be dragged; only the boundary corners move (site plan).
- The picture shows the stages, not every size a user types; the figures follow the input.
- Results of a changed input are simple formulas of the mock, not a calculation. Reliability and carbon-free share stay fixed examples.
- Upload, talk and report buttons lead to example content only.

## Rules not shown yet

- A fault shown on the diagram in red-brown with its word (the colour is only used for "Failed" and missed goals).
- Phone pages other than the result; other languages.
- Library filters by country and release year work on the outlook list; the main list filters voltage, size, country and year on example entries only.
