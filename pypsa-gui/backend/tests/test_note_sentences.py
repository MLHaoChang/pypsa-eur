# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""DC 05d: a scorecard note reads as separate sentences, each ending in a full stop."""

import pytest

from services.adequacy.grid_readiness import _note_sentences as S


@pytest.mark.parametrize(
    "note, want",
    [
        ("", ""),
        ("one clause", "One clause."),
        ("a; b", "A. B."),
        ("already done.", "Already done."),
        ("is it?; yes!", "Is it? Yes!"),
        ("lists as: ", "Lists as:"),
        ("x (a; b); c", "X (a; b). C."),
        ("x [a; b]; c", "X [a; b]. C."),
        ("a ); b", "A ). B."),
        ("no input: Motor rating not set", "No input: Motor rating not set."),
        ("p_nom low; S_k 5 MVA", "p_nom low. S_k 5 MVA."),
        ("a;b", "a;b."),
        ("eGrid offline; b", "eGrid offline. B."),
        ("no unit named “a; b”; c", "No unit named “a; b”. C."),
        ("a; ; b", "A. B."),
    ],
)
def test_note_sentences(note, want):
    assert S(note) == want
