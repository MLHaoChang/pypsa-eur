# The product simulation counts a plant's units

Status: ready-for-agent

`services/adequacy/product_system.py::read_system` reads every generator and Link as one machine that works or is out
as a whole. The electricity runs count a plant of several units unit by unit (E4-56). No page uses `read_system` yet
(issue 16, part 1), so no shown figure is wrong today.

## What to build

- `read_system` takes `island` as the other runs do and reads the units with `copt.unit_sizes`' rule.
- A `Flow` of a plant carries the share of its units that work, so a plant can run at part of its size.
- The units repair independently, as in `services/adequacy/plant_chain.py`, by the same law and not a copy.

## Done when

- A plant entered as four units and the same four machines as rows give the same tonnes and hours short.
- `_batteries` passes the caller's `island` on, in place of None.
- This lands before a page shows a figure of the product simulation.
