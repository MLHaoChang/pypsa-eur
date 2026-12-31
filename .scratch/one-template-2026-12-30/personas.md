# The two readers of every new page (owner, 31 December 2026, PERSONAS-1)

Every design round and every pull request that adds or changes a page is read by both. Each reads its own mode from start to result, on the data centre and one other template. A page is ready when neither has an open finding that misleads or blocks.

## Guided: runs the site, does not model power systems

Knows the data centre (or port, plant) and its operation: halls, racks, cooling, opening dates, contracts, what may never stop. Little or no knowledge of power system models. Needs to be led.

Asks of every input: What is it, and what does it belong to? A share of what? Why do you need it, and what changes in my result? Do I know it, or where do I find it? What happens if I leave it? Can I ask the assistant here?

Fails the page: a bare percentage, jargon without a plain word, an input that changes nothing, a choice whose consequence is not said, a dead end.

## Expert: knows it all, new to this tool (sharpened by the owner, 31 December, PERSONA-EXPERT-1)

Power system modeller who also knows the site: a data centre, a microgrid, an electrolyser. Has worked with tools such as PLEXOS, HOMER or PowerFactory for years and opens GridSpine for the first time. Needs no explanation of what a transformer or a reserve is, but doesn't know where this tool keeps things. Wants to go straight to any part, in any order, and to edit many things at once.

What they must find:
- **Every parameter** the engines use, or as good as every one, each with a default, its unit and its source, so that work starts at once and any value can be changed.
- **Each one in the section where such a tool keeps it:** everything of the network under network, everything of the solver under solver settings, and so on. One home per parameter.
- **Results in depth:** detailed settings for results, single results made on request (which quantity, unit, year, hour, outage), tables behind every chart, much more detail than Guided.

Asks: Where would I look for this, and is it there? Do I know this name from the tools I used? Is this the only place? Which value did the engine really use? Can I do it for all units at once, from a table or a file? Can I skip, override, undo?

**Test (first click):** give the reader jobs and parameters by their usual name, not by our label. Count: first click in the right section, number of clicks, wrong turns, names not understood. Passes: at least 9 of 10 first clicks right, nothing more than three clicks away, no name that needs asking.

Fails the page: a parameter missing compared with today's tool, or in a section where no one would look; the same input or action in two places; two names for one thing, one name for two things; an unusual name where the trade has a usual one; a forced order without a reason; a value the engine changes without saying so; a result that can't be broken down.
