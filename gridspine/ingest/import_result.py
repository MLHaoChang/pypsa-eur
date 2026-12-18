"""
The shared import contract: what every model importer returns, and the registry.

Every importer (Excel input workbook, PSS/E, PowerFactory, PLEXOS) is declared
once in ``DECLARED`` below and lives in ``gridspine/ingest/<id>_import.py``,
providing::

    def read_<id>(paths: Sequence[Path], options: Mapping[str, Any]) -> ImportResult

The registry never imports an importer to list it: ``importers()`` only checks
that the module exists, and the reader is imported when it runs. So listing the
formats does not import ``pypsa``, and the four importers can land in any order
without editing a shared list.

Rules every importer keeps:

- **Pure.** No app, database or web imports; it reads files and returns data.
- **Never drop a row silently.** A source item that does not become part of the
  network is listed in ``report.unmapped`` with the reason; a value the
  importer had to choose is listed in ``report.assumed`` with why. Both stay
  full lists, never summarised as counts.
- **Plain names.** Count keys, parameter names and reasons are what a user
  reads in the preview ("Lines", "Thermal rating"), not raw field codes.
- **JSON-ready values.** ``Assumed.value`` and a suggestion's values must
  survive ``json.dumps(..., allow_nan=False)``: no NaN, no infinity.
- **Sidecars** hold everything the project stores outside ``network.nc``,
  keyed by the project file name they become (``user_ts.json``,
  ``metadata.json``, ...), with JSON-ready content or ``bytes``. Names are
  plain file names (no folders, no ``..``) and never ``RESERVED_SIDECARS``.
- **Errors.** Unreadable files, an unknown format and an importer that cannot
  load all raise ``ImportFormatError`` with a reason the user can read.
- **Hints.** An importer that suspects a value is wrong ("likely kV, not V")
  adds a ``Suggestion`` with ``by="importer"``; the assistant adds its own
  with ``by="assistant"``. Suggestions are proposals the user accepts or
  rejects in the preview: an importer never applies its own suggestion. A
  suggestion with a ``change`` (component, network name, static attributes)
  can be accepted; ``apply_suggestions`` applies accepted ones all or nothing
  and moves each to ``report.applied`` with the values it replaced and the
  rows it ``resolves``, so nothing the importer disclosed disappears. A
  suggestion without a ``change`` is advice only.

Engine cage (owner ruling, 2026-11-17): ``gridspine/ingest/*_import.py`` are
the only modules outside ``producers/`` allowed to import ``pypsa``, because
their output is a ``pypsa.Network``. This module imports no engine; ``pypsa``
appears only as a type hint.
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
import json
import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover - type hint only, keeps the engine out
    import pypsa

DEFAULT_PACKAGE = "gridspine.ingest"
CONFIDENCE = ("high", "medium", "low")
SUGGESTED_BY = ("importer", "assistant")
# Files the project writes itself; an importer's sidecar never replaces them.
RESERVED_SIDECARS = frozenset({"network.nc", "results_state.pkl"})
_WINDOWS_DEVICES = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{i}" for i in range(1, 10)}
    | {f"lpt{i}" for i in range(1, 10)}
)
_FORMAT_ID = re.compile(r"^[a-z][a-z0-9_]*$")


class ImportFormatError(ValueError):
    """
    The files cannot be read as the format the importer handles.

    The message is shown to the user, so it names the file and what is wrong
    in plain words.
    """


def _require_text(value: Any, what: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{what} must be a non-empty string, got {value!r}")


def _require_json(value: Any, what: str) -> None:
    try:
        json.dumps(value, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"{what} must be JSON-ready and finite, got {value!r}"
        ) from exc


@dataclass(frozen=True)
class Unmapped:
    """A source item that did not become part of the network, and why."""

    source_item: str
    reason: str

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        _require_text(self.source_item, "Unmapped.source_item")
        _require_text(self.reason, "Unmapped.reason")


@dataclass(frozen=True)
class Assumed:
    """A value the importer chose because the source did not give one."""

    asset: str
    parameter: str
    value: Any
    why: str

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        _require_text(self.asset, "Assumed.asset")
        _require_text(self.parameter, "Assumed.parameter")
        _require_json(self.value, "Assumed.value")
        _require_text(self.why, "Assumed.why")


@dataclass(frozen=True)
class Suggestion:
    """
    A proposed change the user accepts or rejects in the preview.

    ``target`` is an asset or, for an unmapped item, the source item;
    ``current`` is ``None`` when the value is missing. ``source`` says where
    the proposed value comes from ("catalogue default", "typical for 110 kV
    lines", "sheet Lines, row 12").

    ``change`` is what accepting it does to the network, as
    ``{"component": "Generator", "name": <network name>, "attrs": {<static
    column>: <value>}}``; ``None`` makes it advice only, which the user can
    read but not accept. ``resolves`` names the report rows the change
    replaces: an ``Unmapped.source_item``, or ``"<asset>: <parameter>"`` of an
    ``Assumed`` row. ``apply_suggestions`` applies accepted ones.
    """

    target: str
    parameter: str
    current: Any
    proposed: Any
    why: str
    source: str
    confidence: str
    by: str = "importer"
    change: dict[str, Any] | None = None
    resolves: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        # Frozen: normalise the containers once, so a from_dict list compares equal.
        object.__setattr__(self, "resolves", tuple(self.resolves))
        if self.change is not None:
            object.__setattr__(self, "change", _copy_change(self.change))
        self.validate()

    def validate(self) -> None:
        _require_text(self.target, "Suggestion.target")
        _require_text(self.parameter, "Suggestion.parameter")
        _require_json(self.current, "Suggestion.current")
        _require_json(self.proposed, "Suggestion.proposed")
        _require_text(self.why, "Suggestion.why")
        _require_text(self.source, "Suggestion.source")
        if self.confidence not in CONFIDENCE:
            raise ValueError(f"Suggestion.confidence must be one of {CONFIDENCE}")
        if self.by not in SUGGESTED_BY:
            raise ValueError(f"Suggestion.by must be one of {SUGGESTED_BY}")
        if self.change is not None:
            _require_change(self.change)
        for row in self.resolves:
            _require_text(row, "Suggestion.resolves entry")

    @property
    def id(self) -> str:
        """A stable id from the content, so a preview's choice can be checked at import."""
        blob = json.dumps(asdict(self), sort_keys=True, allow_nan=False)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


_CHANGE_KEYS = {"component", "name", "attrs"}


def _copy_change(change: Any) -> Any:
    if not isinstance(change, Mapping):
        return change  # validate() refuses it with a reason
    out = dict(change)
    if isinstance(out.get("attrs"), Mapping):
        out["attrs"] = dict(out["attrs"])
    return out


def _require_change(change: Any) -> None:
    if not isinstance(change, dict) or set(change) != _CHANGE_KEYS:
        raise ValueError(
            f"Suggestion.change must have exactly the keys {sorted(_CHANGE_KEYS)}, got {change!r}"
        )
    _require_text(change["component"], "Suggestion.change component")
    _require_text(change["name"], "Suggestion.change name")
    attrs = change["attrs"]
    if not isinstance(attrs, dict) or not attrs:
        raise ValueError("Suggestion.change attrs must be a non-empty object")
    for attr, value in attrs.items():
        _require_text(attr, "Suggestion.change attribute")
        if not isinstance(value, (str, int, float, bool)):
            raise ValueError(
                f"Suggestion.change value for {attr!r} must be a single value, got {value!r}"
            )
        _require_json(value, f"Suggestion.change value for {attr!r}")


@dataclass(frozen=True)
class Applied:
    """
    An accepted suggestion as applied: the values it replaced (``before``,
    by attribute) and the report rows it resolved, kept so the report still
    says what the importer could not carry and what the user chose instead.
    """

    suggestion: Suggestion
    before: dict[str, Any]
    resolved_unmapped: list[Unmapped] = field(default_factory=list)
    resolved_assumed: list[Assumed] = field(default_factory=list)

    def __post_init__(self) -> None:
        object.__setattr__(self, "before", dict(self.before))
        object.__setattr__(self, "resolved_unmapped", list(self.resolved_unmapped))
        object.__setattr__(self, "resolved_assumed", list(self.resolved_assumed))
        self.validate()

    def validate(self) -> None:
        if not isinstance(self.suggestion, Suggestion):
            raise TypeError(f"Suggestion entry expected, got {self.suggestion!r}")
        self.suggestion.validate()
        if self.suggestion.change is None:
            raise ValueError("Applied.suggestion must carry a change")
        if set(self.before) != set(self.suggestion.change["attrs"]):
            raise ValueError("Applied.before must name each attribute the change sets")
        for attr, value in self.before.items():
            _require_json(value, f"Applied.before value for {attr!r}")
        for items, kind in (
            (self.resolved_unmapped, Unmapped),
            (self.resolved_assumed, Assumed),
        ):
            for item in items:
                if not isinstance(item, kind):
                    raise TypeError(f"{kind.__name__} entry expected, got {item!r}")
                item.validate()

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Applied:
        return cls(
            suggestion=Suggestion(**data["suggestion"]),
            before=data["before"],
            resolved_unmapped=[
                Unmapped(**u) for u in data.get("resolved_unmapped", [])
            ],
            resolved_assumed=[Assumed(**a) for a in data.get("resolved_assumed", [])],
        )


@dataclass
class ImportReport:
    """What an import read, made, skipped and assumed, for the preview."""

    source_format: str
    source_files: list[str]
    counts: dict[str, int] = field(default_factory=dict)
    unmapped: list[Unmapped] = field(default_factory=list)
    assumed: list[Assumed] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    suggestions: list[Suggestion] = field(default_factory=list)
    #: Suggestions the user accepted, as applied to the network (``apply_suggestions``).
    applied: list[Applied] = field(default_factory=list)

    def __post_init__(self) -> None:
        _require_text(self.source_format, "ImportReport.source_format")
        self.source_files = list(self.source_files)
        self.counts = dict(self.counts)
        self.unmapped = list(self.unmapped)
        self.assumed = list(self.assumed)
        self.warnings = list(self.warnings)
        self.suggestions = list(self.suggestions)
        self.applied = list(self.applied)
        self.validate()

    def validate(self) -> None:
        """Check every field; run again before output, since lists stay mutable."""
        _require_text(self.source_format, "ImportReport.source_format")
        for name in self.source_files:
            _require_text(name, "source file name")
        for name, n in self.counts.items():
            _require_text(name, "count name")
            if not isinstance(n, int) or isinstance(n, bool) or n < 0:
                raise ValueError(
                    f"count for {name!r} must be a non-negative int, got {n!r}"
                )
        for items, kind in (
            (self.unmapped, Unmapped),
            (self.assumed, Assumed),
            (self.suggestions, Suggestion),
            (self.applied, Applied),
        ):
            for item in items:
                if not isinstance(item, kind):
                    raise TypeError(f"{kind.__name__} entry expected, got {item!r}")
                item.validate()
        ids = [s.id for s in self.suggestions]
        if len(set(ids)) != len(ids):
            raise ValueError(
                "the same suggestion is listed twice; one id is one suggestion"
            )
        for text in self.warnings:
            _require_text(text, "warning")

    def to_dict(self) -> dict[str, Any]:
        """A JSON-ready dict; ``json.dumps(..., allow_nan=False)`` accepts it."""
        self.validate()
        out = asdict(self)
        for item in out["suggestions"]:
            item["resolves"] = list(item["resolves"])
        for item in out["applied"]:
            item["suggestion"]["resolves"] = list(item["suggestion"]["resolves"])
        return out

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ImportReport:
        """A report from its dict; a malformed one is an ``ImportFormatError``."""
        try:
            return cls._from_dict(data)
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            raise ImportFormatError(f"The import report is malformed: {exc}") from exc

    @classmethod
    def _from_dict(cls, data: Mapping[str, Any]) -> ImportReport:
        return cls(
            source_format=data["source_format"],
            source_files=data.get("source_files", []),
            counts=data.get("counts", {}),
            unmapped=[Unmapped(**u) for u in data.get("unmapped", [])],
            assumed=[Assumed(**a) for a in data.get("assumed", [])],
            warnings=data.get("warnings", []),
            suggestions=[Suggestion(**s) for s in data.get("suggestions", [])],
            applied=[Applied.from_dict(a) for a in data.get("applied", [])],
        )


@dataclass
class ImportResult:
    """An importer's output: the network, the files stored beside it, the report."""

    network: pypsa.Network
    report: ImportReport
    sidecars: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.sidecars = dict(self.sidecars)
        self.validate()

    def validate(self) -> None:
        """Check the report and every sidecar; ``read`` runs it again."""
        if not isinstance(self.report, ImportReport):
            raise TypeError(f"report must be an ImportReport, got {self.report!r}")
        self.report.validate()
        for name, content in self.sidecars.items():
            _require_sidecar_name(name)
            if not isinstance(content, bytes):
                _require_json(content, f"sidecar {name!r}")


def apply_suggestions(result: ImportResult, ids: Sequence[str]) -> None:
    """
    Apply the accepted suggestions to ``result``, all or nothing.

    Each id must be a current suggestion's ``id`` with a ``change``. Every
    change is checked against the network before any value is set: the
    component and the name exist; each attribute is a static column whose
    type fits the value, a number is finite, and no time series for that
    asset would override it; unit commitment and an extendable capacity do
    not end up together; a minimum per-unit output stays within [0, the
    maximum]; and each ``resolves`` row is in the report. Then the values are
    set, and each suggestion moves to ``applied`` with the values it replaced
    and the rows it resolved. A refusal raises ``ImportFormatError`` and
    leaves the network and the report as they were.
    """
    report = result.report
    by_id = {s.id: s for s in report.suggestions}
    chosen: list[Suggestion] = []
    for sid in dict.fromkeys(ids):
        s = by_id.get(sid)
        if s is None:
            raise ImportFormatError(
                "A chosen suggestion is not one this import makes; preview the files again."
            )
        if s.change is None:
            raise _cannot(s, "it is advice only")
        chosen.append(s)
    edits: list[_Edit] = []
    done: list[Applied] = []
    claimed: set[str] = set()
    for s in chosen:
        df, name = _check_change(result.network, s, edits)
        unmapped = [u for u in report.unmapped if u.source_item in s.resolves]
        assumed = [a for a in report.assumed if _assumed_key(a) in s.resolves]
        found = {u.source_item for u in unmapped} | {_assumed_key(a) for a in assumed}
        missing = [row for row in s.resolves if row not in found]
        if missing:
            raise _cannot(
                s, f"the import does not list {missing[0]!r}, which it replaces"
            )
        # A row two accepted suggestions both resolve is disclosed once, with the first.
        unmapped = [u for u in unmapped if u.source_item not in claimed]
        assumed = [a for a in assumed if _assumed_key(a) not in claimed]
        claimed.update(s.resolves)
        before = {attr: _plain(df.at[name, attr]) for attr in s.change["attrs"]}
        done.append(Applied(s, before, unmapped, assumed))
    _set_all(edits)
    report.unmapped = [u for u in report.unmapped if u.source_item not in claimed]
    report.assumed = [a for a in report.assumed if _assumed_key(a) not in claimed]
    picked = {s.id for s in chosen}
    report.suggestions = [s for s in report.suggestions if s.id not in picked]
    report.applied.extend(done)


@dataclass(frozen=True)
class _Edit:
    """One value ``apply_suggestions`` will set once every change has passed."""

    table: Any
    name: str
    attr: str
    value: Any


def _cannot(s: Suggestion, why: str, detail: str = "") -> ImportFormatError:
    """A refusal that leads with the suggestion in plain words; the engine names follow."""
    tail = f" ({detail})" if detail else ""
    return ImportFormatError(
        f"The suggestion for {s.target} ({s.parameter}) cannot be applied: {why}{tail}."
    )


def _assumed_key(a: Assumed) -> str:
    return f"{a.asset}: {a.parameter}"


def _plain(value: Any) -> Any:
    """A table cell as a JSON value: a numpy scalar as Python, a missing number as None."""
    value = value.item() if hasattr(value, "item") else value
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _set_all(edits: list[_Edit]) -> None:
    """Set every queued value; on any failure put back what was set, then refuse."""
    done: list[tuple[_Edit, Any]] = []
    try:
        for e in edits:
            old = e.table.at[e.name, e.attr]
            e.table.loc[e.name, e.attr] = e.value
            done.append((e, old))
    except Exception as exc:
        failed = e
        for put, old in reversed(done):
            put.table.loc[put.name, put.attr] = old
        raise ImportFormatError(
            f"A chosen suggestion could not be set ({failed.attr} of {failed.name}); "
            "nothing was changed."
        ) from exc


def _check_change(network: Any, s: Suggestion, edits: list[_Edit]) -> tuple[Any, str]:
    """
    Refuse a change the network cannot take as it stands, with the changes
    already queued for the same asset; else queue its edits.
    """
    component, name = s.change["component"], s.change["name"]
    attrs = s.change["attrs"]
    where = f"{component} {name!r}"
    try:
        comp = network.components[component]
    except (KeyError, AttributeError):
        comp = None
    if comp is None or comp.name != component:
        raise _cannot(s, "it names an unknown kind of asset", component)
    df, dynamic = comp.static, comp.dynamic
    if name not in df.index:
        raise _cannot(s, "the network does not hold that asset", where)
    queued = {e.attr: e.value for e in edits if e.table is df and e.name == name}
    for attr, value in attrs.items():
        if attr not in df.columns or not _fits(df[attr].dtype, value):
            raise _cannot(
                s, f"that asset cannot take {value!r} there", f"{where} {attr}"
            )
        if attr in dynamic and name in dynamic[attr].columns:
            raise _cannot(s, "a time series already sets that value", f"{where} {attr}")
        if attr in queued:
            raise _cannot(
                s,
                "another chosen suggestion changes the same value; choose one",
                f"{where} {attr}",
            )
    # The asset as it would be once every queued change and this one are set.
    after = {**queued, **attrs}

    def would_be(attr: str) -> Any:
        if attr in after:
            return after[attr]
        return df.at[name, attr] if attr in df.columns else None

    if (
        ("committable" in after or "p_nom_extendable" in after)
        and bool(would_be("committable"))
        and bool(would_be("p_nom_extendable"))
    ):
        raise _cannot(
            s,
            "unit commitment and an extendable capacity do not go together",
            f"{where} committable, p_nom_extendable",
        )
    if (
        ("p_min_pu" in attrs or "p_max_pu" in attrs)
        and "p_min_pu" in df.columns
        and "p_max_pu" in df.columns
    ):
        low, high = would_be("p_min_pu"), would_be("p_max_pu")
        # A time series bounds every hour: its highest minimum, its lowest maximum.
        if (
            "p_min_pu" not in after
            and "p_min_pu" in dynamic
            and name in dynamic["p_min_pu"].columns
        ):
            low = max(low, dynamic["p_min_pu"][name].max())
        if (
            "p_max_pu" not in after
            and "p_max_pu" in dynamic
            and name in dynamic["p_max_pu"].columns
        ):
            high = min(high, dynamic["p_max_pu"][name].min())
        # A generator's minimum output is not negative; a link or storage unit may run
        # backwards, at most at its full capacity.
        floor = 0.0 if component == "Generator" else -1.0
        if not floor <= low <= high:
            raise _cannot(
                s,
                f"the minimum output {_plain(low)!r} would be outside "
                f"{floor:g} to the maximum {_plain(high)!r}",
                f"{where} p_min_pu, p_max_pu",
            )
    edits.extend(_Edit(df, name, attr, value) for attr, value in attrs.items())
    return df, name


def _fits(dtype: Any, value: Any) -> bool:
    """Whether ``value`` may go into a column of ``dtype`` unchanged in kind and size."""
    kind = getattr(dtype, "kind", "O")
    if kind == "b":
        return isinstance(value, bool)
    # bool is an int subclass: refuse it for a number before testing int.
    if isinstance(value, bool):
        return False
    if kind in "iu":
        if not isinstance(value, int):
            return False
        bits = 8 * getattr(dtype, "itemsize", 8)
        low, high = (
            (-(2 ** (bits - 1)), 2 ** (bits - 1)) if kind == "i" else (0, 2**bits)
        )
        return low <= value < high
    if kind == "f":
        if not isinstance(value, (int, float)):
            return False
        try:
            return math.isfinite(float(value))
        except OverflowError:  # an int too large for a float
            return False
    if kind == "O":
        return isinstance(value, str)
    return False


def _require_sidecar_name(name: Any) -> None:
    """
    A plain file name in the project folder: no folders, no reserved files.

    Compared the way Windows and macOS do (case-insensitive, trailing dots and
    spaces dropped), so "Network.nc" cannot stand in for network.nc there.
    """
    _require_text(name, "sidecar file name")
    if (
        any(ord(c) < 32 or ord(c) == 127 for c in name)
        or "/" in name
        or "\\" in name
        or name.strip() != name
        or name in (".", "..")
        or ":" in name  # a Windows drive ("C:x.json") or alternate stream
    ):
        raise ValueError(f"sidecar file name must be a plain file name, got {name!r}")
    folded = name.casefold().rstrip(". ")
    if folded in {r.casefold() for r in RESERVED_SIDECARS}:
        raise ValueError(
            f"sidecar file name {name!r} is reserved for the project itself"
        )
    if folded.split(".")[0] in _WINDOWS_DEVICES:
        raise ValueError(
            f"sidecar file name {name!r} is a reserved device name on Windows"
        )


Reader = Callable[[Sequence[Path], Mapping[str, Any]], ImportResult]


@dataclass(frozen=True)
class ImporterSpec:
    """
    A registry entry: how the app offers one importer.

    The reader is ``read_<format_id>`` in ``<package>.<format_id>_import``,
    imported only by ``load_reader``.
    """

    format_id: str
    display_name: str
    extensions: tuple[str, ...]
    help: str
    package: str = DEFAULT_PACKAGE
    #: "module:function" taking a path and returning whether the file's
    #: content is this format; how ``for_file`` tells apart importers that
    #: share an extension (``.xlsx``). The module must not import the engine.
    #: Empty: the importer is never chosen by content.
    sniff: str = ""
    #: The importer ``for_file`` picks for a shared extension when no sniff
    #: claims the file, so the extension's own format refuses it in its own
    #: words (``.xlsx``: the Excel input workbook, whose older layouts its
    #: sniff does not list).
    fallback: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.format_id, str) or not _FORMAT_ID.match(self.format_id):
            raise ValueError(
                f"format_id must be lowercase letters, digits and _, got {self.format_id!r}"
            )
        _require_text(self.display_name, "display_name")
        _require_text(self.help, "help")
        exts = tuple(_normalise_ext(e) for e in self.extensions)
        if not exts:
            raise ValueError(
                f"{self.format_id!r} must name at least one file extension"
            )
        object.__setattr__(self, "extensions", exts)

    @property
    def module(self) -> str:
        return f"{self.package}.{self.format_id}_import"

    def is_available(self) -> bool:
        """Whether the importer module is present, checked without importing it."""
        return importlib.util.find_spec(self.module) is not None

    def load_reader(self) -> Reader:
        """
        Import the reader; ImportFormatError when it cannot load.

        Only ImportError is translated (a missing module or dependency); any
        other error raised while importing the module is a bug and propagates.
        """
        try:
            module = importlib.import_module(self.module)
        except ImportError as exc:
            missing = exc.name or self.module
            raise ImportFormatError(
                f"The {self.display_name} importer cannot run: it needs the module "
                f"{missing!r}, which this installation does not have"
            ) from exc
        reader = getattr(module, f"read_{self.format_id}", None)
        if not callable(reader):
            raise ImportFormatError(
                f"The {self.display_name} importer is incomplete: {self.module} "
                f"has no read_{self.format_id}(paths, options)"
            )
        return reader

    def claims(self, path: Path) -> bool:
        """Whether this importer's sniff says ``path`` is its format."""
        if not self.sniff:
            return False
        module, _, func = self.sniff.partition(":")
        try:
            check = getattr(importlib.import_module(module), func)
        except (ImportError, AttributeError):
            return False
        return bool(check(path))


def _normalise_ext(ext: str) -> str:
    _require_text(ext, "file extension")
    ext = ext.strip().lower()
    return ext if ext.startswith(".") else f".{ext}"


DECLARED: tuple[ImporterSpec, ...] = (
    ImporterSpec(
        format_id="excel",
        display_name="Excel input workbook",
        extensions=(".xlsx",),
        help="A workbook with one sheet per asset type, as the app's own template exports it.",
        sniff="gridspine.ingest.xlsx_safe:is_excel_input_workbook",
        fallback=True,
    ),
    ImporterSpec(
        format_id="psse",
        display_name="PSS/E case",
        extensions=(".raw", ".dyr", ".con"),
        help=(
            "A PSS/E .raw network file, optionally with a .dyr dynamic data file "
            "and a .con contingency file."
        ),
    ),
    ImporterSpec(
        format_id="dgs",
        display_name="PowerFactory export (DGS)",
        extensions=(".dgs", ".xlsx"),
        help="A DIgSILENT PowerFactory network exported as a DGS file, or as "
        "its Excel form (one sheet per class).",
        sniff="gridspine.ingest.dgs_xlsx:is_dgs_workbook",
    ),
    ImporterSpec(
        format_id="plexos",
        display_name="PLEXOS model",
        extensions=(".xml", ".zip"),
        help="A PLEXOS model exported as XML, or a .zip of the XML and its CSV data files.",
    ),
)


def importers(declared: Sequence[ImporterSpec] = DECLARED) -> tuple[ImporterSpec, ...]:
    """The declared importers present in this build, sorted by format id."""
    seen: set[str] = set()
    for spec in declared:
        if spec.format_id in seen:
            raise ValueError(f"format id {spec.format_id!r} is declared twice")
        seen.add(spec.format_id)
    return tuple(
        sorted((s for s in declared if s.is_available()), key=lambda s: s.format_id)
    )


def get(format_id: str, declared: Sequence[ImporterSpec] = DECLARED) -> ImporterSpec:
    """The importer for ``format_id``; ImportFormatError names the ones available."""
    available = importers(declared)
    for spec in available:
        if spec.format_id == format_id:
            return spec
    known = ", ".join(s.format_id for s in available) or "none"
    raise ImportFormatError(
        f"No importer {format_id!r} in this build; available: {known}"
    )


def for_extension(
    ext: str, declared: Sequence[ImporterSpec] = DECLARED
) -> list[ImporterSpec]:
    """
    Importers that accept files with ``ext`` (case and leading dot ignored).

    More than one can match (``.xlsx``): the user picks on screen, the app
    never picks silently.
    """
    wanted = _normalise_ext(ext)
    return [s for s in importers(declared) if wanted in s.extensions]


def for_file(path: Path, declared: Sequence[ImporterSpec] = DECLARED) -> ImporterSpec:
    """
    The one importer for the file at ``path``. Its extension decides when one
    importer takes it. When several do (``.xlsx``), the sniffs read the
    content and the one importer that claims it wins; when none does, the
    extension's one ``fallback`` importer takes it and refuses it in its own
    words. A file two importers claim, or one with no claim and no single
    fallback, is refused naming the candidates: the app never picks between
    formats silently.
    """
    path = Path(path)
    candidates = for_extension(path.suffix or ".", declared)
    if not candidates:
        known = sorted({e for s in importers(declared) for e in s.extensions})
        raise ImportFormatError(
            f"{path.name}: no importer reads {path.suffix or 'files without an extension'}"
            f"; this build reads {', '.join(known) or 'nothing'}"
        )
    if len(candidates) == 1:
        return candidates[0]
    claimed = [s for s in candidates if s.claims(path)]
    if len(claimed) == 1:
        return claimed[0]
    if claimed:
        names = ", ".join(s.display_name for s in claimed)
        raise ImportFormatError(
            f"{path.name} reads as more than one format ({names}); "
            "it cannot be imported until it is only one"
        )
    fallback = [s for s in candidates if s.fallback]
    if len(fallback) == 1:
        return fallback[0]
    names = ", ".join(s.display_name for s in candidates)
    raise ImportFormatError(
        f"{path.name} is not a file any of these importers recognise: {names}"
    )


def read(
    format_id: str,
    paths: Sequence[Path],
    options: Mapping[str, Any] | None = None,
    declared: Sequence[ImporterSpec] = DECLARED,
) -> ImportResult:
    """Run one importer and check it kept the contract."""
    spec = get(format_id, declared)
    result = spec.load_reader()([Path(p) for p in paths], dict(options or {}))
    if not isinstance(result, ImportResult):
        raise TypeError(
            f"{spec.module} returned {type(result).__name__}, not ImportResult"
        )
    if result.report.source_format != format_id:
        raise ValueError(
            f"{spec.module} reported source_format {result.report.source_format!r}, "
            f"expected {format_id!r}"
        )
    result.validate()
    return result
