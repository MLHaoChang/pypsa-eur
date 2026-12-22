# The message when the sign-in check cannot reach the database

Status: needs-triage

When the sign-in check fails, the answer is "Auth database unavailable. Start
Postgres (or use a sqlite DATABASE_URL), run alembic upgrade head, then restart
the backend." (`pypsa-gui/backend/main.py`). A user of a busy server reads it too
and can do none of that.

To decide: a sentence for users, with the instructions kept in the server log.
`pypsa-gui/frontend/src/auth/localMode.ts` matches the words "Auth database
unavailable", so both change together.
