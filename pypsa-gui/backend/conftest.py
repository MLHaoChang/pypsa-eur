"""
Rootdir conftest for the pypsa-gui backend suite.

Registers plugins and shortens long test IDs; the suite's fixtures live in
tests/conftest.py. A plugin that adds command-line options has to be loaded
from here (or `-p`), not from tests/conftest.py's `pytest_plugins`, which
pytest refuses below rootdir.
"""

import hashlib

pytest_plugins = ["tests._shard"]

# Longest str or bytes parameter value that pytest may use as a test ID.
_MAX_ID_VALUE = 500


def pytest_make_parametrize_id(val, argname):
    """
    Name a long str or bytes parameter by its length and hash, not its content.

    pytest's default ID is the whole value: 50 MB test names, and a 1 MB line in
    a CI shard's `-vv` log. None keeps the default ID. pytest 9.2 limits IDs
    itself, so this hook can go once pixi.lock has it.
    """
    if not isinstance(val, (str, bytes)) or len(val) <= _MAX_ID_VALUE:
        return None
    data = val.encode("utf-8", "surrogatepass") if isinstance(val, str) else val
    kind = "str" if isinstance(val, str) else "bytes"
    return f"{argname}-{kind}{len(val)}-{hashlib.sha256(data).hexdigest()[:8]}"
