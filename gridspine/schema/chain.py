"""
The study-chain record a handoff pack is tied to: one check for every pack (DC 47, DC 50).

A record is cited by its fingerprint and the name of its stage together: a digest alone does not say
which stage it pins.
"""

import re

from gridspine.schema.contracts import ContractError, quoted

_FINGERPRINT = re.compile(r"[0-9a-f]{64}")
_STAGE = re.compile(r"[a-z]+(_[a-z]+)*")


def check_fingerprint(where, fingerprint) -> None:
    """Refuse a fingerprint that is not 64 lower-case hex digits, by ``where``."""
    if not (isinstance(fingerprint, str) and _FINGERPRINT.fullmatch(fingerprint)):
        raise ContractError(
            f"{where}: chain_fingerprint {quoted(fingerprint)} is not 64 lower-case hex digits"
        )


def check_stage(where, stage) -> None:
    """Refuse a stage that is not a plain lower-case name (``time_base``), by ``where``."""
    if not (isinstance(stage, str) and _STAGE.fullmatch(stage)):
        raise ContractError(
            f"{where}: chain_stage {quoted(stage)} is not a stage's name"
        )


def chain_record(where, fingerprint, stage) -> dict:
    """The manifest keys of the record cited, ``{}`` when none is; one given without the other is refused."""
    if fingerprint is None and stage is None:
        return {}
    if fingerprint is not None:
        check_fingerprint(where, fingerprint)
    if stage is not None:
        check_stage(where, stage)
    if fingerprint is None or stage is None:
        raise ContractError(
            f"{where}: give chain_fingerprint and chain_stage together, or neither"
        )
    return {"chain_fingerprint": fingerprint, "chain_stage": stage}
