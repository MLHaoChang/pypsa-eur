"""
`ReportDocument` — the one document shape the study-report feature reads and
writes (WP1 of docs/superpowers/plans/2026-09-28-llm-report-generation-increment-1.md).

The writer (WP5) renders it to `.docx`; the generator (WP3) fills its
sections; the viewer (WP7) shows it; the round trip (increment 3) merges an
edited Word file back into it. Nothing in here is a table cell or a figure
the model wrote: tables and figures are rendered from the evidence by code
and REFERENCED from the prose through `TableRef` / `FigureRef` blocks.

`extra="ignore"` on every model, as `models/upload_schemas.py::UploadMeta`
does, so a v1 reader loads a file a later schema wrote. `schema_version` is a
`Literal[1]` rather than an `int` so a genuinely incompatible file fails at
the boundary with a clear ValidationError instead of half-loading.
"""
from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field as PField, field_validator, model_serializer


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore")


# ── blocks ──────────────────────────────────────────────────────────────────

class Paragraph(_Model):
    type: Literal["paragraph"] = "paragraph"
    md: str


class Bullets(_Model):
    type: Literal["bullets"] = "bullets"
    items: list[str]


class TableRef(_Model):
    type: Literal["table_ref"] = "table_ref"
    table_id: str
    caption: str | None = None


class FigureRef(_Model):
    type: Literal["figure_ref"] = "figure_ref"
    figure_id: str
    caption: str | None = None


class Callout(_Model):
    """
    A tagged box: a required disclosure carried verbatim from the evidence, an
    evidence gap, or a "not established" statement. `kind` is closed so the
    writer's style mapping (`Disclosure` / `Gap` / sentence) cannot silently
    receive a fourth kind it has no style for.
    """

    type: Literal["callout"] = "callout"
    kind: Literal["disclosure", "gap", "not_established"]
    text: str


class Field(_Model):
    type: Literal["field"] = "field"
    key: str
    value: str


Block = Annotated[
    Paragraph | Bullets | TableRef | FigureRef | Callout | Field,
    PField(discriminator="type"),
]


# ── sections ────────────────────────────────────────────────────────────────

class VerifiedNumber(_Model):
    text: str
    path: str


class SectionAudit(_Model):
    """The number audit's verdict (WP3): a check, not a rewrite."""

    unverified: list[str] = PField(default_factory=list)
    verified: list[VerifiedNumber] = PField(default_factory=list)


SectionSource = Literal["llm", "user_edit", "code"]
# The completeness enum of the EH reference-design spec (§4): a section that
# was not established is STATED with its note, never omitted.
SectionStatus = Literal["ok", "not_established", "skipped"]


class Section(_Model):
    section_id: str
    heading: str
    source: SectionSource
    status: SectionStatus
    blocks: list[Block] = PField(default_factory=list)
    note: str | None = None
    audit: SectionAudit = PField(default_factory=SectionAudit)
    # Increment 3 (WP12, additive): a Word comment the reviewer left on this
    # section becomes the instruction the next regenerate uses when none is
    # given explicitly (the job clears it on the new version); `comments`
    # keeps every comment verbatim so the viewer can show them.
    pending_instruction: str | None = None
    comments: list[str] = PField(default_factory=list)
    # UX review N9 (additive): which of the four categories the section belongs to
    # (investment | grid_plan | reliability | operation); None for the summary
    # and the pipeline appendix. A stored report from before has none.
    category: str | None = None
    # AA-05 Y1 (additive): a section declared as a summary lists the section
    # ids whose evidence facts its prose may quote in a strict job (one level,
    # `report_job.admitted_facts`). None: the section admits its own slice only.
    summarises: list[str] | None = None

    @model_serializer(mode="wrap")
    def _undeclared_as_before(self, handler):
        # Stored-format ruling: an undeclared section serializes byte-equal
        # to before Y (no `summarises` key in the version file or a dump).
        data = handler(self)
        if self.summarises is None:
            data.pop("summarises", None)
        return data


# ── tables and figures (rendered by code, referenced by blocks) ─────────────

class Table(_Model):
    table_id: str
    columns: list[str]
    rows: list[list[str]]
    caption: str | None = None
    # JSON pointer into the evidence the rows came from, for the audit and
    # the viewer's citation.
    source_path: str | None = None
    # Columns of figures a .docx right-aligns (a "— (reason)" cell stays left); left out of
    # the stored JSON when empty, so an older table is written byte-equal.
    right_columns: list[int] = PField(default_factory=list, exclude_if=lambda v: not v)


class Figure(_Model):
    figure_id: str
    # File name under `reports/<report_id>/figures/`; the store resolves it.
    png_file: str
    caption: str | None = None
    source_path: str | None = None


# ── the document ────────────────────────────────────────────────────────────

ReportMode = Literal["evidence_only", "generated"]
# Increment 2: how a bound user template renders (`docx_reader.TemplateMode`,
# repeated here so the model does not import the reader).
TemplateMode = Literal["tagged", "untagged"]


class RevisedFrom(_Model):
    """Study harness 07c (GK B R7): the version a comment revision was made
    from, by its stored file's digest (`store.version_sha256`), and the
    comment it addressed."""

    version: int
    digest: str
    comment_id: str


# The one value `ReportDocument.figures_format` has today; any other reads as absent.
FIGURES_FORMAT = 1


def known_figures_format(value: Any) -> int | None:
    """A stored mark, or None for one that is missing, malformed or not known."""
    return value if type(value) is int and value == FIGURES_FORMAT else None


class ReportDocument(_Model):
    schema_version: Literal[1] = 1
    report_id: str
    version: int
    title: str
    language: str = "en"
    created_at: str  # ISO 8601, UTC
    # sha256 of the canonical evidence (WP2); the viewer compares it with the
    # current collector hash to show "evidence changed since v3".
    evidence_hash: str
    profile_id: str | None = None
    model: str | None = None
    mode: ReportMode
    # Increment 2: the upload id of a user template (`kind="report_template"`),
    # bound through `POST …/reports/{id}/template`; None → the default writer.
    template_file_id: str | None = None
    sections: list[Section] = PField(default_factory=list)
    tables: dict[str, Table] = PField(default_factory=dict)
    figures: dict[str, Figure] = PField(default_factory=dict)
    # 07c: set only on a comment revision, and left out of the stored JSON
    # when None, so a version that is not a revision is written byte-equal to
    # before (GK B R7). `store.save_version` sets it on every write.
    revised_from: RevisedFrom | None = PField(default=None, exclude_if=lambda v: v is None)
    # business-case 19: the report variant (variant, n, study_id) a new report was
    # generated with; kept on a regenerate, left out of the stored JSON when None.
    variant: dict | None = PField(default=None, exclude_if=lambda v: v is None)
    # How the report's figures were read (`FIGURES_FORMAT`), set by the server when all of them are
    # read anew. A later version keeps its base's figures, so it keeps this value, absent too. Not
    # shown and not exported; left out of the stored JSON when None.
    figures_format: int | None = PField(default=None, exclude_if=lambda v: v is None)

    @field_validator("figures_format", mode="before")
    @classmethod
    def _unknown_is_absent(cls, value: Any) -> int | None:
        return known_figures_format(value)


class ReportMeta(_Model):
    """`reports/<report_id>/meta.json` — what the list route shows per report."""

    report_id: str
    title: str
    created_at: str
    updated_at: str
    latest_version: int
    mode: ReportMode
    evidence_hash: str
    profile_id: str | None = None
    model: str | None = None
    # WP3's job writes `{repairs, prose_failures, sections, language, aborted}`
    # here after the save; the store carries it through a later `save_version`
    # (WP6). Free-form on purpose: the job record is the authority on its shape.
    generation: dict | None = None
    # Increment 2 (WP11): the bound template's mode and detected language,
    # set when the template is bound, and the last accepted mapping plan of
    # an untagged template (`template_untagged.MappingPlan` as a dict) so a
    # re-export does not re-ask the model. All three are carried through a
    # later `save_version` exactly as `generation` is, and cleared on unbind.
    template_mode: TemplateMode | None = None
    template_language: str | None = None
    mapping_plan: dict | None = None
    # Increment 3 (WP12/WP13, additive): the upload id (`kind="report_roundtrip"`)
    # of the last edited copy merged into this report, None until one was.
    roundtrip_file_id: str | None = None
    # Study harness 07f-b (GK B E1): `{version, fields}` while a report job
    # has saved version n but not yet written `fields` (its `generation` and
    # settings) for it. The save clears those fields in the same write and
    # the job's last write removes the mark, so a mark that stays says that
    # version n has none of them, never version n-1's. Any JSON value loads:
    # the store reads a malformed one as every field unrecorded (GK B F2),
    # never as an unreadable meta that hides the report.
    settings_unrecorded: dict | list | str | int | float | bool | None = None
