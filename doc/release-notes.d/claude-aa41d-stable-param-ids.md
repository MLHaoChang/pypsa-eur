* Fix(pypsa-gui): a report-jobs read-back test no longer builds its zipped docx parameter at collection, so every pytest-xdist worker collects the same test ids; a test guards against it.
