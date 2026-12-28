# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
What the parsers of user-written files share: reading the YAML text, and
naming a wrong value in a refusal.
"""

import math
import reprlib

import yaml

from gridspine.schema.contracts import ContractError

#: Bounds of ``load_yaml``: the characters of a document, its nesting, and the
#: characters of one whole number (Python writes at most 4300 digits).
MAX_WRITTEN_CHARS = 4_000_000
MAX_DEPTH = 50
MAX_INT_CHARS = 3000
#: Up to this many values and characters, ``short`` is ``repr``.
_SMALL_VALUES, _SMALL_CHARS = 100, 500
_SMALL_INT_BITS = 256
#: What PyYAML raises for a value it has no Python value for, e.g. the date
#: 2030-02-31 or ``!!bool maybe``.
_UNREADABLE = (
    ValueError,
    KeyError,
    AttributeError,
    IndexError,
    OverflowError,
    TypeError,
)


class UnreadableYaml(ContractError, yaml.YAMLError):
    """A document ``load_yaml`` refuses; whoever handles invalid YAML handles it."""


class _Short(reprlib.Repr):
    def __init__(self):
        super().__init__()
        self.maxlevel, self.maxstring = 2, 60

    def repr_int(self, x, level):
        if x.bit_length() <= _SMALL_INT_BITS:
            return repr(x)
        return (
            f"a whole number of about {int(x.bit_length() * math.log10(2)) + 1} digits"
        )


_SHORT = _Short()


def _is_small(v) -> bool:
    todo, values, chars = [v], 1, 0
    while todo:
        x = todo.pop()
        if isinstance(x, (str, bytes)):
            chars += len(x)
        elif isinstance(x, int) and x.bit_length() > _SMALL_INT_BITS:
            return False
        elif isinstance(x, dict):
            values += 2 * len(x)
            if values <= _SMALL_VALUES:
                todo += [*x.keys(), *x.values()]
        elif isinstance(x, (list, tuple, set, frozenset)):
            values += len(x)
            if values <= _SMALL_VALUES:
                todo += x
        if values > _SMALL_VALUES or chars > _SMALL_CHARS:
            return False
    return True


def short(v) -> str:
    """
    ``repr(v)`` for a small value, else its first few entries; never built
    in full first.
    """
    if _is_small(v):
        return repr(v)
    text = _SHORT.repr(v)
    return text if len(text) <= _SMALL_CHARS else text[:_SMALL_CHARS] + "..."


def clip(text) -> str:
    """A refusal's text, its middle left out when a long name makes it long."""
    text = str(text)
    return text if len(text) <= 4000 else f"{text[:3000]} ... {text[-900:]}"


def is_finite_number(v) -> bool:
    """A finite number a float can hold, and not a bool."""
    try:
        return (
            isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
        )
    except OverflowError:
        return False


def text_name(where, field, v) -> str:
    """``str(v)`` of a name; a list, a mapping or a huge number is refused."""
    if (
        isinstance(v, (dict, list, tuple, set, frozenset))
        or isinstance(v, int)
        and v.bit_length() > _SMALL_INT_BITS
    ):
        raise ContractError(f"{where}.{field} must be a name, got {short(v)}")
    return str(v)


class _Loader(yaml.SafeLoader):
    """``SafeLoader`` that keeps the line of the value it is building."""

    line = 0

    def construct_object(self, node, deep=False):
        self.line = node.start_mark.line + 1
        return super().construct_object(node, deep)


def _check_nodes(root) -> None:
    """Refuse a document past the bounds above, by its nodes."""
    chars, depth, open_, todo = {}, {}, set(), [(root, False)]
    while todo:
        node, done = todo.pop()
        k = id(node)
        if k in chars:
            continue
        if isinstance(node, yaml.ScalarNode):
            if any("\ud800" <= c <= "\udfff" for c in node.value):
                raise UnreadableYaml(
                    f"line {node.start_mark.line + 1}: a text holds a character that cannot be written"
                )
            if node.tag == "tag:yaml.org,2002:int" and len(node.value) > MAX_INT_CHARS:
                raise UnreadableYaml(
                    f"line {node.start_mark.line + 1}: a whole number has more than {MAX_INT_CHARS} digits"
                )
            chars[k], depth[k] = len(node.value) + 1, 1
            continue
        kids = (
            [x for pair in node.value for x in pair]
            if isinstance(node, yaml.MappingNode)
            else node.value
        )
        if not done:
            if k in open_:
                raise UnreadableYaml(
                    f"line {node.start_mark.line + 1}: the value contains itself"
                )
            open_.add(k)
            todo.append((node, True))
            todo += [(x, False) for x in kids]
            continue
        open_.discard(k)
        chars[k] = 1 + sum(chars[id(x)] for x in kids)
        depth[k] = 1 + max((depth[id(x)] for x in kids), default=0)
        if depth[k] > MAX_DEPTH:
            raise UnreadableYaml(
                f"line {node.start_mark.line + 1}: values are nested more than {MAX_DEPTH} deep"
            )
        if chars[k] > MAX_WRITTEN_CHARS:
            raise UnreadableYaml(
                f"line {node.start_mark.line + 1}: the value is longer than {MAX_WRITTEN_CHARS} characters"
            )


def load_yaml(text: str | bytes):
    """
    ``yaml.safe_load`` for a user's text, or a file's bytes (UTF-8). Raises ``yaml.YAMLError`` as that
    does, and ``UnreadableYaml`` for a document it could not build or that is
    past the bounds above. Aliases are read.
    """
    if isinstance(text, bytes):
        try:
            text = text.decode("utf-8")
        except UnicodeDecodeError:
            raise UnreadableYaml("the file is not UTF-8 text") from None
    if len(text) > MAX_WRITTEN_CHARS:
        raise UnreadableYaml(f"the file is longer than {MAX_WRITTEN_CHARS} characters")
    loader = _Loader(text)
    try:
        try:
            node = loader.get_single_node()
        except RecursionError:
            raise UnreadableYaml(
                f"values are nested more than {MAX_DEPTH} deep"
            ) from None
        if node is None:
            return None
        _check_nodes(node)
        try:
            return loader.construct_document(node)
        except _UNREADABLE as exc:
            raise UnreadableYaml(
                f"line {loader.line}: a value cannot be read as its type"
            ) from exc
    finally:
        loader.dispose()
