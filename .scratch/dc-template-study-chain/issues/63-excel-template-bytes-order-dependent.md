<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 63 excel_workbook.template_bytes() depends on earlier template builds

Status: needs-triage
Review: GK B
Size: S
Source: follow-up from issue 03 (fuel-cell candidate), pre-existing on master 95c83b2d
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

`services/excel_workbook.template_bytes()` returns different bytes depending on which template builders ran earlier in the same process, so a test's outcome can depend on test order. Seen while working on issue 03; not caused by it.

## Acceptance

- `template_bytes()` is a pure function of its inputs: a test calls it before and after running other template builders and gets equal bytes.
