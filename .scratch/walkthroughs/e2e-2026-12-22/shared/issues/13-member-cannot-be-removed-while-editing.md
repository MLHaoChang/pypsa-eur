# Shared walk 13: An owner cannot change or remove a member who holds the edit lock

Status: needs-triage
Severity: minor
Area: shared layer (e2e-2026-12-22)

## What happens

`PUT /members` answers 409 `project_locked` while the member has the project open for editing, so an open tab can put off a removal for as long as it stays open. Design D8 gates members on the lock.

## Where

Owner decision: let the owner's role change through and release the lock.

## Evidence

Seen live. Once the lock was free, a card already open was refused `confirmation_revoked`, as it should be.
