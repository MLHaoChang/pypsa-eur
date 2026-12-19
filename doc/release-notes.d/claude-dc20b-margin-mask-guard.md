* Fix(pypsa-gui): The firm-capacity reserve margin no longer reads an activity mask it cannot compute as "every unit active". Only a component frame the network lacks reads as empty; an unknown period, a label that is not a period or a frame without an `active` column now raises instead of crediting a later vintage in an earlier period.

* Fix(pypsa-gui): A RAM record's N-k above the firm-power setting's cap of 20 is refused by name instead of being applied, and a sizing result whose firm-power facts could not be read says why (`periods_reason`).
