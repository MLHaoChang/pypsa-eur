# Importing a PSS/E .raw proposes the case title comment as the project name

Status: needs-triage
Severity: polish
Area: grid (e2e walkthrough 2026-12-09)

## What I saw

New project > Import file > case14.raw: the 'Project name' field is filled with 'tests bus names and switched shunts', the free text of the RAW's title line. The dialog's own rule falls back to the file name only for 'unnamed network'.

## Why it matters

A sentence is a poor project name and a poor folder name; the file stem (case14) is what the user recognises.

## Suggested fix

For PSS/E, DGS and RAW imports propose the file stem; keep the title line as the project note (model_import_service.py, ModelImportDialog.tsx).
