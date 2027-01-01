"""Pure, unconfirmed document clues from existing readers' in-memory output.

No clue authorizes use or changes a model. Page numbers are one based; table
header evidence has page None. All competing values remain available to callers.
"""

from dataclasses import asdict, dataclass, fields
import re
import unicodedata

from services.document_values import normal, numbers, quoted_currencies


@dataclass(frozen=True)
class Candidate:
    value: str | int
    page: int | None
    quote: str


@dataclass(frozen=True)
class Readability:
    with_text: tuple[int, ...] = ()
    without_text: tuple[int, ...] = ()
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class DocumentFacts:
    kind: str = "other"
    kinds: tuple[str, ...] = ()
    why: tuple[Candidate, ...] = ()
    sure: bool = False
    title: tuple[Candidate, ...] = ()
    publisher: tuple[Candidate, ...] = ()
    edition: tuple[Candidate, ...] = ()
    release_year: tuple[Candidate, ...] = ()
    region: tuple[Candidate, ...] = ()
    currency: tuple[Candidate, ...] = ()
    money_year: tuple[Candidate, ...] = ()
    decimal_mark: str | None = None
    readable: Readability = Readability()
    marks: tuple[Candidate, ...] = ()
    choose: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        """Return detached JSON-compatible lists, retaining every citation."""

        def lists(value):
            if isinstance(value, dict):
                return {key: lists(item) for key, item in value.items()}
            if isinstance(value, (tuple, list)):
                return [lists(item) for item in value]
            return value

        return lists(asdict(self))


_KIND_WORDS = {
    "price_report": r"\b(?:price report|price list|cost report|prices of)\b",
    "data_sheet": r"\b(?:data\s*sheet|technical specifications)\b",
    "grid_code": r"\b(?:grid code|connection requirements)\b",
    "tariff": r"\b(?:tariff|network charges)\b",
    "hourly_values": r"\b(?:hourly values|hourly series)\b",
}
_KIND_PATTERNS = {
    kind: re.compile(pattern, re.I) for kind, pattern in _KIND_WORDS.items()
}
_REGION = re.compile(
    r"\b(Europe|European Union|Germany|France|United Kingdom|United States|China|India|Australia|Canada|Denmark|Sweden|Norway|Finland|Spain|Italy|Netherlands|Poland|Austria|Switzerland)\b",
    re.I,
)
_YEAR = r"(?:19|20)\d{2}"
_MONEY = re.compile(
    rf"\b(?:prices? (?:of|in)\s+({_YEAR})|in\s+({_YEAR})\s+(?:euros?|dollars?|pounds?|EUR|USD|GBP)|(?:EUR|USD|GBP|CHF)\s*({_YEAR})|real\s+({_YEAR}))\b",
    re.I,
)
_RELEASE = re.compile(
    rf"\b(?:published|released|edition|publication(?: year)?)\s*[:,-]?\s*(?:in\s+)?({_YEAR})\b",
    re.I,
)
_PRICE_CONTEXT = re.compile(
    r"\b(?:prices?|costs?|capex|opex|tariffs?|charges?)\b", re.I
)
_METADATA_CONTEXT = re.compile(
    r"\b(?:published|publication|released|edition|identifier|reference|archive)\b", re.I
)
_SELF_CLASSIFICATION_WITH_CLAUSE = re.compile(
    r"^(?:this(?: document| file)?|it|the (?:document|file))\s+is\b[^.;]*[,;]\s*\S",
    re.I,
)
_CURRENCY_WORDS = {
    "EUR": r"\beuros?\b",
    "CAD": r"\bCanadian dollars?\b",
    "USD": r"\b(?:US|U\.S\.|United States) dollars?\b",
    "AUD": r"\bAustralian dollars?\b",
    "NZD": r"\bNew Zealand dollars?\b",
    "GBP": r"\b(?:British pounds?|pounds? sterling)\b",
    "CHF": r"\bSwiss francs?\b",
}
_MARK = re.compile(
    r"\b(?:confidential|all rights reserved|licensed to\b[^.;\n]*)", re.I
)


def _clean(text):
    return normal(
        re.sub(
            r"<[^>]*>",
            "",
            "".join(
                c
                for c in str(text)
                if c in "\n\t" or not unicodedata.category(c).startswith("C")
            ),
        )
    )


def facts(pages=None, table=None, filename="") -> DocumentFacts:
    """Offer deterministic clues; filename hints alone are always uncertain.

    Heading fields inspect only the first eight nonempty lines on the first ten
    and last three pages. Regions require a title or explicit scope statement.
    Repeated identical clues retain their earliest citation, not extra votes.
    """
    if isinstance(pages, dict):
        filename = filename or pages.get("source", {}).get("filename", "")
        pages = pages.get("pages", [])
    texts = list(pages or [])
    found = {
        field.name: []
        for field in fields(DocumentFacts)
        if field.name
        in {
            "title",
            "publisher",
            "edition",
            "release_year",
            "region",
            "currency",
            "money_year",
            "marks",
        }
    }
    evidence = {kind: [] for kind in _KIND_PATTERNS}
    decimal = set()
    present, absent = [], []

    def add(name, value, page, quote):
        if not any(c.value == value for c in found[name]):
            found[name].append(Candidate(value, page, quote))

    for index, raw in enumerate(texts):
        page = index + 1
        text = _clean(raw)
        (present if text else absent).append(page)
        if not text:
            continue
        headings = [_clean(line) for line in str(raw).splitlines() if _clean(line)][:8]
        bounded = index < 10 or index >= len(texts) - 3
        if bounded:
            for line_index, line in enumerate(headings):
                title = re.match(r"title\s*:\s*(.+)", line, re.I)
                if title or (
                    index == 0
                    and line_index == 0
                    and not re.match(r"(?:contents|\d{4})$", line, re.I)
                ):
                    add("title", title[1] if title else line, page, line)
                for name, pattern in (
                    ("publisher", r"^(?:publisher\s*:|published by\b\s*:?)\s*(.+)$"),
                    ("edition", r"^edition\s*:?\s*([^,;.]+)"),
                ):
                    match = re.search(pattern, line, re.I)
                    if match:
                        add(name, match[1].strip(), page, line)
        # Lines preserve numeric separators and sentence context for provenance.
        for line in [_clean(line) for line in str(raw).splitlines() if _clean(line)]:
            for kind, pattern in _KIND_PATTERNS.items():
                if (
                    pattern.search(line)
                    and not evidence[kind]
                    and not _SELF_CLASSIFICATION_WITH_CLAUSE.search(line)
                ):
                    evidence[kind].append(Candidate(kind, page, line))
            for match in _RELEASE.finditer(line):
                add("release_year", int(match[1]), page, line)
            for sentence in re.split(r"(?<=[.!?])\s+", line):
                # Metadata and reference clauses cannot establish price bases.
                # Separate a genuine basis clause after an edition/publication
                # clause, while leaving ordinary monetary lists together.
                clauses = (
                    re.split(r"[,;]\s+(?=[A-Za-z])", sentence)
                    if _METADATA_CONTEXT.search(sentence)
                    else [sentence]
                )
                for clause in clauses:
                    if not _PRICE_CONTEXT.search(clause) or _METADATA_CONTEXT.search(
                        clause
                    ):
                        continue
                    for match in _MONEY.finditer(clause):
                        add(
                            "money_year",
                            int(next(v for v in match.groups() if v)),
                            page,
                            clause,
                        )
            for code, pattern in _CURRENCY_WORDS.items():
                if re.search(pattern, line, re.I):
                    add("currency", code, page, line)
            for code in sorted(
                quoted_currencies(
                    re.sub(r"\b(EUR|USD|GBP|CHF)(?=\d{4}\b)", r"\1 ", line)
                )
                - {"$"}
            ):
                add("currency", code, page, line)
            for match in _MARK.finditer(line):
                add("marks", match[0], page, line)
            if any(
                c.page == page and c.quote == line for c in found["title"]
            ) or re.match(r"(?:region|coverage|geographic scope)\s*:", line, re.I):
                for match in _REGION.finditer(line):
                    add("region", match[0], page, line)
            for token in numbers(line):
                if token["value"] is not None and re.search(r"[.,]", token["text"]):
                    # Shared numeric reader rejects ambiguous three-digit fractions.
                    parts = re.split(r"[.,]", token["text"])
                    if len(parts) == 2 and (len(parts[1]) != 3 or parts[0] == "0"):
                        decimal.add(next(c for c in token["text"] if c in ".,"))
                elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+,\d+", token["text"]):
                    decimal.add(",")
                elif re.fullmatch(r"\d{1,3}(?:,\d{3})+\.\d+", token["text"]):
                    decimal.add(".")
    if table:
        headers = [str(h) for h in table.get("headers", [])]
        if any(
            re.fullmatch(r"(?:time|timestamp|datetime|hour)", h, re.I) for h in headers
        ) and len(table.get("rows", [])) in {8760, 8784}:
            evidence["hourly_values"].append(
                Candidate("hourly_values", None, ", ".join(headers))
            )
    kinds = tuple(kind for kind, clues in evidence.items() if clues)
    why = tuple(clue for kind in kinds for clue in evidence[kind])
    # Empty documents have no filename-derived facts.
    if not kinds and (present or table):
        kinds = tuple(
            kind
            for kind, pattern in _KIND_PATTERNS.items()
            if pattern.search(filename.replace("_", " "))
        )
        why = tuple(Candidate(kind, None, filename) for kind in kinds)
    notes = []
    if len(decimal) > 1:
        notes.append("Conflicting decimal marks; choose a decimal convention.")
    unreadable = []
    for page in absent:
        if unreadable and unreadable[-1][-1] == page - 1:
            unreadable[-1].append(page)
        else:
            unreadable.append([page])
    reading_notes = tuple(
        f"pages {group[0]} to {group[-1]} are pictures; their text can't be read"
        if len(group) > 1
        else f"page {group[0]} is a picture; its text can't be read"
        for group in unreadable
    )
    if not present and not table:
        reading_notes += ("No readable text.",)
    return DocumentFacts(
        kind=kinds[0] if kinds else "other",
        kinds=kinds,
        why=why,
        sure=len(kinds) == 1
        and any(c.page is not None or c.quote != filename for c in why),
        **{name: tuple(values) for name, values in found.items()},
        decimal_mark=next(iter(decimal)) if len(decimal) == 1 else None,
        readable=Readability(tuple(present), tuple(absent), reading_notes),
        choose=tuple(
            name
            for name, values in found.items()
            if len(values) > 1 and name != "marks"
        ),
        notes=tuple(notes),
    )
