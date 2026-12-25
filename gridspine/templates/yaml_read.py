"""
Reads the YAML files of the template libraries.

A file that ships with gridspine (``templates/data``) is read with libyaml's
safe loader where PyYAML was built with it: it builds the same data as
PyYAML's own (pinned for every shipped file in
``tests/gridspine/test_shipped_yaml.py``), several times faster. Any other
file, such as a project's own library, is a user's: ``load_yaml`` reads it,
PyYAML's own loader with its bounds and refusals. The file is read at
each call and nothing is kept, so a changed file is seen and a caller may
change what it gets.
"""

from pathlib import Path

import yaml

from gridspine.schema.refusal import load_yaml

SHIPPED = Path(__file__).resolve().parent / "data"
FAST_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def read_yaml(path):
    """The data in the YAML file at ``path``."""
    path = Path(path)
    if path.resolve().parent == SHIPPED:
        return yaml.load(path.read_text(), Loader=FAST_LOADER)
    return load_yaml(path.read_bytes())
