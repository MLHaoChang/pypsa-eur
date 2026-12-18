"""
A versioned model set with a data freeze (GC-01, TRGC 01/02).

Every study a grid-compliance pack exports (TRGC 01/02 onwards) must say
which data its plant model was built from. Freezing takes the campus
description and the study parameters, writes them in one canonical form and
hashes it: the SHA-256 is the ``data_hash`` and the model set's id is
derived from it, so refreezing identical inputs gives the same id.

Canonical form (``canonical``): JSON with sorted keys and no whitespace.

* Dict key order does not matter; list order does (a list is a sequence:
  the order of tap positions or dispatch points is data).
* A tuple is written as a list.
* A number is hashed by its value: an integral float is written as an int,
  so ``1`` and ``1.0`` hash the same. ``True`` stays a boolean, not ``1``.
* numpy scalars become the plain Python value they hold.
* Refused, naming the path: NaN or infinity, a dict key that is not a
  string, and any other type (a pandas object, a set, a numpy array...).
  A frozen input must be plain data, and a NaN has no stable meaning.

The timestamp (``created_utc``) records when the freeze happened. It is not
hashed: two freezes of the same data at different times are the same model
set.

``freeze`` itself lives in ``ingest/aggregate.py``: it builds both variants
(``ingest/campus.build_campus``), and ``schema/`` imports only ``schema/``.
Every export pack embeds ``manifest(model_set, variant)``.

stdlib/numpy only, like every other contract in ``schema/``.
"""

import copy
import dataclasses
import datetime
import hashlib
import json
import math
import types

import numpy as np

from gridspine.schema.contracts import ContractError

#: The two plant models TRGC 01/02 ask for.
VARIANTS = ("detailed", "aggregated")
#: The model set id's prefix and the number of hash digits it carries.
ID_PREFIX = "ms-"
ID_DIGITS = 12


def _plain(obj, path):
    if obj is None or isinstance(obj, (bool, str)):
        return obj
    if isinstance(obj, np.generic):
        return _plain(obj.item(), path)
    if isinstance(obj, int):
        return int(obj)
    if isinstance(obj, float):
        if not math.isfinite(obj):
            raise ContractError(
                f"model set: {path} is {obj}; a frozen value must be finite"
            )
        return int(obj) if obj.is_integer() else obj
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if not isinstance(k, str):
                raise ContractError(
                    f"model set: {path} has key {k!r} of type {type(k).__name__}; "
                    "keys must be strings"
                )
            out[k] = _plain(v, f"{path}.{k}")
        return out
    if isinstance(obj, (list, tuple)):
        return [_plain(v, f"{path}[{i}]") for i, v in enumerate(obj)]
    raise ContractError(
        f"model set: {path} is a {type(obj).__name__}; only plain JSON data "
        "(dict, list, str, number, bool, None) can be frozen"
    )


def canonical(campus_spec, params) -> str:
    """
    The canonical string of the inputs a model set is frozen from (see
    the module docstring for the rules).
    """
    plain = {
        "campus": _plain(campus_spec, "campus"),
        "params": _plain(params, "params"),
    }
    return json.dumps(
        plain, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    )


def data_hash(campus_spec, params) -> str:
    """SHA-256 (hex) of ``canonical(campus_spec, params)``."""
    return hashlib.sha256(canonical(campus_spec, params).encode("ascii")).hexdigest()


@dataclasses.dataclass(frozen=True)
class ModelSet:
    """
    One frozen model set: its id, the hash of its inputs, when it was
    frozen, and each variant's ``model_hash`` (computed at the freeze).

    The frozen data is held privately and every accessor returns a copy, so
    nothing a caller does to what it reads changes the model set or its
    manifest: ``params``, ``specs`` (the campus description of each variant;
    ``specs["aggregated"]`` is None when only the detailed model was
    frozen), ``unit_map`` (each aggregated unit -> the detailed units it
    stands for; empty without an aggregated variant) and ``assumptions``
    (what the aggregation left out, one line each).
    """

    model_set_id: str
    data_hash: str
    created_utc: str
    model_hashes: types.MappingProxyType
    _params: dict = dataclasses.field(repr=False)
    _specs: dict = dataclasses.field(repr=False)
    _unit_map: dict = dataclasses.field(repr=False)
    assumptions: tuple = ()

    @property
    def params(self) -> dict:
        return copy.deepcopy(self._params)

    @property
    def specs(self) -> dict:
        return copy.deepcopy(self._specs)

    @property
    def unit_map(self) -> dict:
        return copy.deepcopy(self._unit_map)

    def spec(self, variant: str) -> dict:
        """
        A copy of the campus description of ``variant``; refused when the
        variant is unknown or was not frozen.
        """
        _check_variant(self, variant)
        return copy.deepcopy(self._specs[variant])


def _check_variant(ms, variant):
    if variant not in VARIANTS:
        raise ContractError(
            f"model set {ms.model_set_id}: unknown variant {variant!r}; allowed {list(VARIANTS)}"
        )
    if ms.model_hashes.get(variant) is None:
        raise ContractError(
            f"model set {ms.model_set_id}: the {variant} variant was not frozen"
        )


def model_hash(spec) -> str:
    """SHA-256 (hex) of one variant's campus description, canonical form."""
    return data_hash(spec, {})


def new_model_set(
    campus_spec, params, *, aggregated=None, unit_map=None, assumptions=None, now=None
) -> ModelSet:
    """
    A ``ModelSet`` from the detailed campus description and the study
    parameters (both in ``data_hash``), the aggregated description derived
    from them (in its own ``model_hash``, not in ``data_hash``: it follows
    from the inputs), and the freeze time ``now`` (a timezone-aware
    datetime; default the current UTC time). Every hash is computed here,
    once.
    """
    h = data_hash(campus_spec, params)
    now = now or datetime.datetime.now(datetime.UTC)
    if now.tzinfo is None:
        raise ContractError("model set: the freeze time must be timezone-aware")
    created = now.astimezone(datetime.UTC).isoformat(timespec="seconds")
    specs = {
        "detailed": copy.deepcopy(campus_spec),
        "aggregated": None if aggregated is None else copy.deepcopy(aggregated),
    }
    hashes = {v: None if specs[v] is None else model_hash(specs[v]) for v in VARIANTS}
    return ModelSet(
        model_set_id=ID_PREFIX + h[:ID_DIGITS],
        data_hash=h,
        created_utc=created,
        model_hashes=types.MappingProxyType(hashes),
        _params=copy.deepcopy(params),
        _specs=specs,
        _unit_map=copy.deepcopy(unit_map or {}),
        assumptions=tuple(assumptions or ()),
    )


def manifest(ms: ModelSet, variant: str) -> dict:
    """
    What every export pack (GC-04..06) embeds to name the model it was
    written from: ``model_set_id``, ``data_hash``, ``variant`` and
    ``model_hash``. ``data_hash`` names the inputs; ``model_hash`` (the
    SHA-256 of the variant's own campus description, same canonical form,
    taken at the freeze) names the model itself, so an aggregated model that
    a later version of the aggregation code derives differently from the
    same inputs does not pass under the same manifest.
    """
    _check_variant(ms, variant)
    return {
        "model_set_id": ms.model_set_id,
        "data_hash": ms.data_hash,
        "variant": variant,
        "model_hash": ms.model_hashes[variant],
    }


#: The keys of a stored model set (``to_dict``), in that order.
STORED_KEYS = (
    "model_set_id",
    "data_hash",
    "created_utc",
    "model_hashes",
    "params",
    "specs",
    "unit_map",
    "assumptions",
)


def to_dict(ms: ModelSet) -> dict:
    """
    The model set as plain data (GC-04e's model-set store writes it as
    JSON): every field, the frozen data included, so ``from_dict`` can
    check it.
    """
    return {
        "model_set_id": ms.model_set_id,
        "data_hash": ms.data_hash,
        "created_utc": ms.created_utc,
        "model_hashes": dict(ms.model_hashes),
        "params": ms.params,
        "specs": ms.specs,
        "unit_map": ms.unit_map,
        "assumptions": list(ms.assumptions),
    }


def from_dict(d) -> ModelSet:
    """
    The model set ``to_dict`` wrote, rebuilt by ``new_model_set`` from its
    frozen data and checked against what it states: its id, ``data_hash``
    and each variant's ``model_hash`` must be what that data hashes to, so a
    stored file that was edited never cites under a false id. ``unit_map``
    and ``assumptions`` follow from the inputs and are not hashed (as at the
    freeze), so they are taken as stored.
    """
    if not isinstance(d, dict) or set(d) != set(STORED_KEYS):
        got = sorted(d) if isinstance(d, dict) else type(d).__name__
        raise ContractError(
            f"stored model set: expected the keys {list(STORED_KEYS)}, got {got}"
        )
    who = f"stored model set {d['model_set_id']!r}"
    specs = d["specs"]
    if not isinstance(specs, dict) or set(specs) != set(VARIANTS):
        raise ContractError(f"{who}: specs must hold the variants {list(VARIANTS)}")
    try:
        created = datetime.datetime.fromisoformat(d["created_utc"])
    except (TypeError, ValueError) as exc:
        raise ContractError(
            f"{who}: created_utc {d['created_utc']!r} is not an ISO time"
        ) from exc
    if created.tzinfo is None:
        raise ContractError(f"{who}: created_utc {d['created_utc']!r} has no time zone")
    ms = new_model_set(
        specs["detailed"],
        d["params"],
        aggregated=specs["aggregated"],
        unit_map=d["unit_map"],
        assumptions=d["assumptions"],
        now=created,
    )
    stated = (d["model_set_id"], d["data_hash"], d["created_utc"], d["model_hashes"])
    if stated != (ms.model_set_id, ms.data_hash, ms.created_utc, dict(ms.model_hashes)):
        raise ContractError(
            f"{who} does not match its frozen data (it hashes to {ms.model_set_id}); "
            "it was changed after the freeze"
        )
    return ms
