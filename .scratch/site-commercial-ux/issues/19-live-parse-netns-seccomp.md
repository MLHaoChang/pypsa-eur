<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 19 Live fetch: a network namespace and a seccomp filter for the parser child

Status: needs-triage
Blocked by: 05 L4 PR4 (#2886, the parser sandbox) and PR4b (the fetch core)
Source: GK B (104) on SCU 05 PR4b's plan (Q2), after the residual GK B (103) recorded in issue 05.
Model: opus. Review: GK B, and the dedicated security review.

## Problem

The parser child (`services/library/live_parse_sandbox.py`) has OS rlimits, an empty environment, an empty working directory and a Python import blocker, but no network namespace and no seccomp filter. A native-code exploit in a parser library (pypdf, the XML parser) could still open a socket, or fork where `RLIMIT_NPROC` does not bind.

PR4b narrows the root case: its K1 check refuses live fetch when the API runs as uid 0, or holds `CAP_SYS_ADMIN` or `CAP_SYS_RESOURCE` (`live_fetch_policy.process_refusal`). The operator doc asks for a non-root API user. The kernel-level guard is still missing.

## Wanted

- On Linux, start the child in an unprivileged network namespace (`unshare(CLONE_NEWNET)` with a user namespace) where the kernel allows one, and say what happens where it does not.
- A seccomp filter that denies `socket`, `connect`, `fork`, `clone` (new processes) and `execve` in the child. It needs a libseccomp binding added to the environment (pixi.toml, gui-requirements.txt), or a hand-built BPF filter that is reviewed as such.
- Tests that a child which tries each of those calls is killed or refused, and that the API process is unaffected.

## Why not in PR4b

Both changes belong in `live_parse_sandbox.py`, which #2886 owns. The seccomp binding is a new dependency, and pixi.toml was #2886's file during PR4b.
