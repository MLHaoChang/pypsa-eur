# The message when the sign-in check cannot reach the database

Status: ready-for-agent

When the sign-in check fails, the answer is "Auth database unavailable. Start
Postgres (or use a sqlite DATABASE_URL), run alembic upgrade head, then restart
the backend." (`pypsa-gui/backend/main.py`). A user of a busy server reads it too
and can do none of that.

Decided by the UX reviewer: users read "Signing in is not possible just now,
because the server cannot reach its user data. Try again in a moment. If this
goes on, tell the person who runs the server." The instructions stay in the
server log.
`pypsa-gui/frontend/src/auth/localMode.ts` matches the words "Auth database
unavailable", so both change together.
