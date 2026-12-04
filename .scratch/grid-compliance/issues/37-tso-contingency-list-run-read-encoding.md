<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# TSO contingency list: the run reads its copy as UTF-8, like the upload

Status: needs-triage
Review: GK A2
Size: S
Type: task
Source: GK A2 OK on #2375 (GC-36), nit 2

## What is left

The upload decodes the list as UTF-8 (`utf-8-sig`, `put_contingency_list`). The run passes its copy's
`Path` to `gridspine.ingest.contingency_list.read_contingency_list`, which reads it with `path.read_text()`
in the locale encoding. On a host whose locale is not UTF-8, a list with non-ASCII names (bus or
contingency labels) can read differently at run time than it did at upload, or fail to read.

## Done when

- The run's copy of the list and its label map are read as UTF-8 (`utf-8-sig`), the same as the upload.
- A test with a non-ASCII contingency label run under a non-UTF-8 locale (or a patched default encoding)
  screens the same set the upload reported.
