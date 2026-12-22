"""Where an engine input comes from: one list for the whole app (owner decision SOURCE-FLAG-1).

The ids are the study chain's (``record.PROVENANCES``). This module holds the words a reader sees, the order of
strength (GK GridSpine (12)), the rule for a calculated value, and the mapping of the older vocabularies onto the
list. The plan and the reviewers' conditions are in ``.scratch/value-sources/spec.md``.

"Where from" and "assumed" are two facts: a library value nobody chose is from the library and assumed.

Pure: no project is read here.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Any

from services.study_chain.record import PROVENANCES

UNRECORDED_WORD = "Source not recorded"
#: Each id's words. The first is the default; a record names another one itself. None: the record must name it
#: (a result is called after its step).
WORDS: dict[str, tuple[str, ...] | None] = {
    "measured": ("Measured",),
    "code": ("Grid code", "Standard"),
    "user": ("Entered by hand",),
    "imported": ("From a file",),
    "library": ("Library", "Datasheet"),
    "research": ("Research", "Industry figure"),
    "assumed": ("Default, no source", UNRECORDED_WORD),
    "calculated": ("Calculated",),
    "result": None,
}
#: The ids that stay assumed until the user keeps or replaces the value.
_ASSUMED = frozenset({"library", "research", "assumed"})


@dataclass(frozen=True)
class Input:
    """One direct input of a calculated value: its name inside a sentence, its source and the value as shown."""

    label: str
    source: Source
    shown: str | None = None


@dataclass(frozen=True)
class Source:
    kind: str
    word: str | None = None
    #: ``{text, edition, clause, year, url}``, each optional.
    reference: Mapping[str, Any] | None = None
    #: The user confirmed a default. It never confirms a limit (``unconfirmed``).
    kept: bool = False
    #: A limit read from an uploaded code that nobody has confirmed against its quote.
    unconfirmed: bool = False
    #: The direct inputs of a calculated value.
    inputs: tuple[Input, ...] = ()

    def __post_init__(self):
        if self.kind not in PROVENANCES:
            raise ValueError(
                f"a source must be one of {', '.join(PROVENANCES)}, not {self.kind}"
            )
        words = WORDS[self.kind]
        if self.word is None:
            if words is None:
                raise ValueError("a result needs a word: the name of its step")
            object.__setattr__(self, "word", words[0])
        elif words is not None and self.word not in words:
            raise ValueError(
                f"the word for {self.kind} must be one of {', '.join(words)}, not {self.word}"
            )
        if (self.kind == "calculated") != bool(self.inputs):
            raise ValueError(
                "a calculated value needs its inputs, and only a calculated value has them"
            )


UNRECORDED = Source("assumed", word=UNRECORDED_WORD)


def calculated(inputs: Iterable[Input]) -> Source:
    return Source("calculated", inputs=tuple(inputs))


def _named(source: Source) -> bool:
    return bool(source.reference)


def strength(source: Source) -> int:
    """Higher is stronger. A calculated value has the strength of its weakest input. A result of a step does not
    pass that step's own assumptions on (GK GridSpine, ruling 2), so it ranks with a measured value here."""
    if source.kind == "calculated":
        return min(strength(i.source) for i in source.inputs)
    if source.word == UNRECORDED_WORD:
        return 0
    if source.kind == "library" and source.word == "Datasheet":
        # a datasheet nobody named proves nothing
        return 7 if _named(source) else 0
    return {
        "assumed": 1,
        "research": 2,
        "library": 3,
        "user": 5 if _named(source) else 4,
        "imported": 5 if _named(source) else 4,
        "code": 6,
        "measured": 8,
        "result": 8,
    }[source.kind]


def weakest(sources: Iterable[Source]) -> Source:
    """The weakest source; the first of several equally weak ones."""
    return min(sources, key=strength)


def is_assumed(source: Source) -> bool:
    if source.kind == "calculated":
        return any(is_assumed(i.source) for i in source.inputs)
    if source.unconfirmed:
        return True
    if source.kind == "library" and source.word == "Datasheet" and _named(source):
        return False
    return source.kind in _ASSUMED and not source.kept


def _input_words(i: Input) -> str:
    if is_assumed(i.source):
        return f"an assumed {i.label}" + (f" of {i.shown}" if i.shown else "")
    return f"{i.label} {i.shown}" if i.shown else i.label


def text(source: Source) -> str:
    """The source as the reader sees it, the same on every surface."""
    if source.kind == "calculated":
        parts = [_input_words(i) for i in source.inputs]
        head = f"{', '.join(parts[:-1])} and " if len(parts) > 1 else ""
        return f"Calculated from {head}{parts[-1]}"
    if source.kind == "result":
        out = f"Result of {source.word}"
    else:
        out = str(source.word)
    ref = source.reference or {}
    cited = [str(ref[k]) for k in ("text", "edition", "clause", "year") if ref.get(k)]
    out = ", ".join([out, *cited])
    return f"{out} · confirmed" if source.kept and not source.unconfirmed else out


#: The older vocabularies' words. "datasheet" is not here: it needs a reference (``from_word``).
_OLD_WORDS: dict[str, Source] = {
    **{
        w: Source("user")
        for w in (
            "user",
            "client-supplied",
            "declared",
            "customised",
            "entered",
            "request",
        )
    },
    **{w: Source("imported") for w in ("imported", "file", "uploaded", "network")},
    "measured": Source("measured"),
    "library": Source("library"),
    "research": Source("research"),
    "code": Source("code"),
    "grid_code": Source("code"),
    "extracted": Source("code", unconfirmed=True),
    **{
        w: Source("assumed")
        for w in ("assumed", "default", "illustrative", "placeholder", "template")
    },
}


def from_word(word: Any, reference: Mapping[str, Any] | None = None) -> Source:
    """The source an older record's word stands for. An unknown word, and a "datasheet" that names no sheet (the
    app itself wrote that word for an edited number), read as not recorded: the weakest, never a stronger one."""
    if word == "datasheet" and reference:
        return Source("library", word="Datasheet", reference=reference)
    known = _OLD_WORDS.get(word) if isinstance(word, str) else None
    if known is None:
        return UNRECORDED
    return replace(known, reference=reference) if reference else known
