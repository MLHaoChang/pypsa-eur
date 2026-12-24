# 07 Two sessions of the same account both get the edit lock

Status: ready-for-agent (rechecked 2026-12-22: still present)

Step 9. `POST /projects/{id}/lock` from two separate logins of admin@example.com both answer `{yours: true}`. A second browser or device of one account edits the same project with no warning. Confirm this is the intended lock identity (user, not session). If not, key the lock on the session so the second tab sees "held by you in another window". GK B (app backend).


## Comments

**2026-12-09** Owner decision PROJ-07 (a): the edit lock is per browser session, and a second window sees "held by you in another window". A GK B package.
