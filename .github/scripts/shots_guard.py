#!/usr/bin/env python3
# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Screenshot guard (SHOTS-SMALL-1): only `.small.png` images under `.scratch/`.

    python .github/scripts/shots_guard.py <base-sha> [<head-ref>]

Fails when the PR adds or changes a PNG under `.scratch/` that is not named
`*.small.png`, or whose longest side is over SHOTS_MAX px (default 800, what
`scripts/coord/shots.sh` writes). Checks only files the PR touches, so full-size
PNGs already on master stay. Reads width and height from the PNG header, so it
needs no image library. A byte cap would not work: a `.small` copy of an image
already under 800 px can be larger in bytes than its source.
"""

import os
import struct
import subprocess
import sys

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def git(*args: str, text: bool = True):
    return subprocess.run(
        ["git", *args], check=True, capture_output=True, text=text
    ).stdout


def png_size(data: bytes) -> tuple[int, int] | None:
    """(width, height) from the IHDR chunk, or None when it is not a PNG."""
    if len(data) < 24 or not data.startswith(PNG_MAGIC) or data[12:16] != b"IHDR":
        return None
    return struct.unpack(">II", data[16:24])


def problems(path: str, data: bytes, limit: int) -> list[str]:
    out = []
    if not path.endswith(".small.png"):
        out.append(
            "full-size name: commit the `.small.png` copy from scripts/coord/shots.sh instead"
        )
    size = png_size(data)
    if size is None:
        out.append("not a readable PNG")
    elif max(size) > limit:
        out.append(
            f"{size[0]}x{size[1]} px: longest side is over {limit} px; run scripts/coord/shots.sh"
        )
    return out


def main(argv: list[str]) -> int:
    if not 1 <= len(argv) <= 2:
        print("usage: shots_guard.py <base-sha> [<head-ref>]", file=sys.stderr)
        return 2
    base, head = argv[0], (argv[1] if len(argv) == 2 else "HEAD")
    limit = int(os.environ.get("SHOTS_MAX", "800"))
    mb = git("merge-base", base, head).strip()
    changes = git(
        "diff", "--name-status", "--no-renames", "-z", mb, head, "--", ".scratch"
    ).split("\0")
    bad = 0
    for status, path in zip(changes[0::2], changes[1::2]):
        if status not in ("A", "M") or not path.lower().endswith(".png"):
            continue
        data = git("show", f"{head}:{path}", text=False)
        for why in problems(path, data, limit):
            print(f"::error file={path}::{path}: {why} (SHOTS-SMALL-1)")
            bad += 1
    if not bad:
        print("No full-size PNG added under .scratch/.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
