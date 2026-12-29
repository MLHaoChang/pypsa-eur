# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
Read JSONL comments; emit the first-line review markers of configured reviewers as TSV.

PREMERGE_REVIEWER_LOGINS holds the GitHub logins whose verdicts count, separated by
spaces. With none set the script stops with an error.
"""

import json
import os
import re
import sys

VERDICT = re.compile(
    r"^(GK|UX|SECOND PASS|SECURITY|FINANCE) (NOT OK|OK) @([0-9a-f]{7,40})"
)
LOOKS_LIKE_VERDICT = re.compile(
    r"(?:GK|UX|SECOND PASS|SECURITY|FINANCE) (?:NOT OK|OK) @[0-9a-f]{7,40}"
)
MARKS = re.compile(r"[*_`~]")
REVIEWER = r"(GK|GATEKEEPER|UX|SECOND[\s-]+PASS|SECURITY|FINANCE)\b"
NOT_OK = r"\bNOT\W{0,2}OK\b"
# A first line that starts with a reviewer and says NOT OK, before any other "OK", or
# that starts with NOT OK and names its reviewer.
UNREADABLE_NOT_OK = re.compile(
    rf"(?:VERDICT\W+)?(?:{REVIEWER}(?:(?!\bOK\b).)*?{NOT_OK}"
    rf"|{NOT_OK}(?:\W*[0-9a-f]{{7,40}})?\W+(?:(?:BY|FROM)\s+)?{REVIEWER})",
    re.IGNORECASE,
)
# Any other first line with a NOT OK in capitals before another "OK", except a reply.
OTHER_NOT_OK = re.compile(rf"(?!(?i:RE)\b(?!-))(?:(?!\bOK\b).)*?{NOT_OK}")
NAMED = re.compile(rf"\b{REVIEWER}", re.IGNORECASE)
UNKNOWN = "?"  # no OK clears it: the comment has to be edited


def kind_of(name):
    name = re.sub(r"[\s-]+", " ", name.upper())
    return "GK" if name == "GATEKEEPER" else name


def unreadable_not_ok(line):
    """The reviewer whose NOT OK this line is, UNKNOWN when it names not one, or None."""
    text = re.sub(r"^[\W\d]+", "", MARKS.sub("", line))
    if loose := UNREADABLE_NOT_OK.match(text):
        return kind_of(loose[1] or loose[2])
    if not OTHER_NOT_OK.match(text):
        return None
    named = {kind_of(m[1]) for m in NAMED.finditer(text)}
    return named.pop() if len(named) == 1 else UNKNOWN


def verdicts(comments, allowed_logins):
    # Sessions share one GitHub login, so this tells an allowed account from
    # another one, not which session wrote the verdict.
    allowed = {login.lower() for login in allowed_logins}
    for number, raw in enumerate(comments, 1):
        if not raw.strip():
            continue
        try:
            comment = json.loads(raw)
            if not isinstance(comment, dict) or not isinstance(
                comment.get("body"), str
            ):
                raise ValueError("expected an object with a string body")
        except (ValueError, TypeError) as exc:
            print(
                f"comment line {number}: invalid JSON comment: {exc}", file=sys.stderr
            )
            continue
        login = comment.get("login") or ""
        lines = [line for line in comment["body"].splitlines() if line.strip()]
        for index, line in enumerate(lines):
            match = VERDICT.match(line) if index == 0 else None
            loose = unreadable_not_ok(line) if index == 0 and not match else None
            if match and login.lower() in allowed:
                yield match.groups()
            elif loose and login.lower() in allowed:
                # Fail closed: it blocks until that reviewer posts a readable OK, or, when
                # it names no single reviewer, until the comment is edited.
                print(f"unreadable NOT OK by {login}: {line[:80]}", file=sys.stderr)
                yield loose, "NOT OK", "unreadable"
            elif LOOKS_LIKE_VERDICT.search(line):
                print(
                    f"skipped verdict by {login or 'unknown'}: {line[:60]}",
                    file=sys.stderr,
                )


def main():
    allowed = os.environ.get("PREMERGE_REVIEWER_LOGINS", "").split()
    if not allowed:
        print(
            "verdicts: PREMERGE_REVIEWER_LOGINS names no reviewer login",
            file=sys.stderr,
        )
        return 2
    for marker in verdicts(sys.stdin, allowed):
        print("\t".join(marker))
    return 0


if __name__ == "__main__":
    sys.exit(main())
