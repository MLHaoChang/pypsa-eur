# Shared walk 13: An owner cannot change or remove a member who holds the edit lock

Status: ready-for-agent
Severity: minor
Area: shared layer (e2e-2026-12-22)

## What happens

`PUT /members` answers 409 `project_locked` while the member has the project open for editing, so an open tab can put off a removal for as long as it stays open. Design D8 gates members on the lock.

## Where

Owner decision MEMBER-LOCK-1: an owner's removal or role change goes through at once. The member's edits are saved first.

## Evidence

Seen live. Once the lock was free, a card already open was refused `confirmation_revoked`, as it should be.
