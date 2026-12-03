#!/usr/bin/env python3
# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Doc size guard (RETRO-TOKENS-1): agent must-read docs stay small.

    python .github/scripts/doc_size_guard.py [<repo-root>]

Sessions load these files early and carry them in context on every later turn,
so their size is paid once per turn for the life of a session. Fails when one
is over its cap. A file that needs more room moves a section to its own file
behind a pointer (the harness README's "Feature reference", the area files
`review-gk-a.md` / `review-gk-b.md`), rather than raising the cap.
"""

import os
import sys

CAPS = {
    # The chat-harness contract; feature reference lives in harness/docs/.
    "pypsa-gui/backend/harness/README.md": 50_000,
    # Rules both gatekeepers apply; area rulings live in review-gk-a/-b.md.
    "docs/agents/review-gk.md": 52_000,
    "docs/agents/review-gk-a.md": 30_000,
    "docs/agents/review-gk-b.md": 30_000,
}


def main() -> int:
    root = sys.argv[1] if len(sys.argv) > 1 else "."
    failed = False
    for rel, cap in CAPS.items():
        path = os.path.join(root, rel)
        if not os.path.exists(path):
            print(f"::error file={rel}::{rel} is missing; update CAPS in {__file__}")
            failed = True
            continue
        size = os.path.getsize(path)
        if size > cap:
            print(
                f"::error file={rel}::{rel} is {size} bytes, over its {cap}-byte cap. "
                "Move a section to its own file behind a pointer instead of raising the cap."
            )
            failed = True
        else:
            print(f"{rel}: {size}/{cap} bytes")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
