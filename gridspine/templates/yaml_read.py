"""
Reads the YAML files of the template libraries.

A file that ships with gridspine (``templates/data``) is read with libyaml's
safe loader where PyYAML was built with it: it builds the same data as
PyYAML's own (pinned for every shipped file in
``tests/gridspine/test_shipped_yaml.py``), several times faster. Any other
file, such as a project's own library, keeps PyYAML's own loader, so a
malformed one is refused with the same text as before. The file is read at
each call and nothing is kept, so a changed file is seen and a caller may
change what it gets.
"""

from pathlib import Path

import yaml

SHIPPED = Path(__file__).resolve().parent / "data"
FAST_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def read_yaml(path):
    """The data in the YAML file at ``path``."""
    path = Path(path)
    loader = FAST_LOADER if path.resolve().parent == SHIPPED else yaml.SafeLoader
    return yaml.load(path.read_text(), Loader=loader)
