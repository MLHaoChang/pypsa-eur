## What it means

The units, batteries or grid links whose sudden loss the rest of the site must cover, each one on its own. Leave it empty to cover every unit with on/off decisions, every battery that can respond, and each grid import link. Once you pick one, only the picked ones are covered. A fuel cell or turbine built as a link from a fuel bus is a unit too. For a unit with on/off decisions made of several modules, the loss is one module that runs. Where such a unit has a ramp limit or is built as a link, that module counts at its full output. Then more stays online than needed, and the plan can cost noticeably more. The results name everything else that gives power to the site, such as a generator without on/off decisions. A name that is not a unit, battery or link of the network stops the run with a message.

## Example

To cover only the loss of the grid connection, list the grid import link by its name.
