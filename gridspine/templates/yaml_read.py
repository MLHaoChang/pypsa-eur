"""
Reads the YAML files of the template libraries.

A file that ships with gridspine (``templates/data``) is read with libyaml's
safe loader where PyYAML was built with it: it builds the same data as
PyYAML's own (pinned for every shipped file in
``tests/gridspine/test_shipped_yaml.py``), several times faster. Any other
file, such as a project's own library, is a user's: ``load_yaml`` reads it,
PyYAML's own loader with its bounds and refusals. Every call reads the file.
Only shipped files keep their last successful parse, reused while both text
and loader are unchanged. Each caller receives an independent copy.
"""

from copy import deepcopy
from pathlib import Path
from threading import Lock

import yaml

from gridspine.schema.refusal import load_yaml

SHIPPED = Path(__file__).resolve().parent / "data"
FAST_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
_PARSED: dict[Path, tuple[str, type, object]] = {}
_LOCK = Lock()


def read_yaml(path):
    """The data in the YAML file at ``path``."""
    path = Path(path)
    resolved = path.resolve()
    if resolved.parent == SHIPPED:
        text, loader = resolved.read_text(), FAST_LOADER
        with _LOCK:
            entry = _PARSED.get(resolved)
        if entry is None or entry[0] != text or entry[1] is not loader:
            # Concurrent misses may both parse. Publish only a complete result.
            entry = (text, loader, yaml.load(text, Loader=loader))
            with _LOCK:
                _PARSED[resolved] = entry
        return deepcopy(entry[2])
    return load_yaml(path.read_bytes())
