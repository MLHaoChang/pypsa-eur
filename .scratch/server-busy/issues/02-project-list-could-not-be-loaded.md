# The project list says "No saved root projects yet" when it could not be loaded

Status: ready-for-agent

When the project list cannot be loaded, `ProjectsHomePage.tsx` shows the text for
an empty list: "No saved root projects yet. Start a new project". Beside the
message that the request was refused, it reads as if the projects were gone.

Decided by the UX reviewer: say "Your projects could not be loaded. Try again in
a moment." with a "Try again" button, and no invitation to start a project. The
text for a list that is really empty stays as it is.
