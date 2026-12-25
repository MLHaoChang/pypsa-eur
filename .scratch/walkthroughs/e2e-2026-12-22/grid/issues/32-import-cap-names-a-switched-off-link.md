# An import cap that names a switched-off link stops the run

Status: ready-for-agent
Severity: minor
Review: GK A
Area: solver (found in the review of #3443)

## Evidence

`import_energy_cap_mwh_per_year` with two links in `import_energy_links`, one of them switched off: the run ends with "not all values found in index 'name'".

## What is wrong

`_wrap_with_import_energy_cap` (`services/solver/adequacy.py`) reads the flow of every named link. One that is switched off is not in the model.

## Wanted

The cap counts the links in service. One that is switched off is named in the log, as an unknown name is. A test with one of two links off, and with both off.
