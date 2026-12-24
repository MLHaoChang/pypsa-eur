"""
Short test IDs for long parameter values (`pytest_make_parametrize_id` in the
rootdir `conftest.py`).

pytest's default ID for a string is the string itself, so a test parametrized
on a 1 MB value printed a 1 MB line into the CI log.

The cases below are parametrized on real long values and read the ID pytest
gave them, so they fail if the hook is changed or no longer loaded.
"""

from __future__ import annotations

import hashlib

import pytest

S500, S501 = "a" * 500, "a" * 501
B500, B501 = b"a" * 500, b"a" * 501
SURROGATE = "\ud800" * 501


def _short(kind: str, data: bytes, length: int = 501, arg: str = "value") -> str:
    return f"{arg}-{kind}{length}-{hashlib.sha256(data).hexdigest()[:8]}"


def _param_id(request) -> str:
    return request.node.name.split("[", 1)[1].removesuffix("]")


# One parametrize, so equal-length and equal-content values share a namespace.
# None: at the limit the hook leaves the ID to pytest, whose own default for a
# value this long differs between versions (pytest 9.2 uses the argument index).
_CASES = [
    (S500, None),
    (S501, _short("str", b"a" * 501)),
    ("b" * 501, _short("str", b"b" * 501)),
    (B500, None),
    (B501, _short("bytes", b"a" * 501)),
    (SURROGATE, _short("str", b"\xed\xa0\x80" * 501)),
    ("short", "short"),
    (7, "7"),
]
_EXPECTED = dict(_CASES)


@pytest.mark.parametrize("value", [value for value, _ in _CASES])
def test_only_a_value_over_500_long_gets_a_short_id(request, value):
    want = _EXPECTED[value]
    got = _param_id(request)
    if want is None:
        assert not got.startswith(("value-str", "value-bytes"))
    else:
        assert got == want


@pytest.mark.parametrize("value, status", [(S501, "too_long"), ("ok", "fine")])
def test_the_short_part_of_a_pair_keeps_its_own_id(request, value, status):
    first = _short("str", b"a" * 501) if value == S501 else "ok"
    assert _param_id(request) == f"{first}-{status}"


@pytest.mark.parametrize("value", [S501], ids=["named"])
def test_an_explicit_id_wins(request, value):
    assert _param_id(request) == "named"
