# 07 Two sessions of the same account both get the edit lock

Status: needs-triage

Step 9. `POST /projects/{id}/lock` from two separate logins of admin@example.com both answer `{yours: true}`. A second browser or device of one account edits the same project with no warning. Confirm this is the intended lock identity (user, not session). If not, key the lock on the session so the second tab sees "held by you in another window". GK B (app backend).

