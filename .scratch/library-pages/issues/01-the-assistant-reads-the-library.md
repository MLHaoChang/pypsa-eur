# The assistant reads the Library

Status: ready-for-agent
Owner: CODEX-C

Build one typed read tool for listing a Library shelf, searching the Library, saying whether an entry fits the open project, and reading Library values over the years and by region. Use the same words and project access rules as the Library pages. Return answers in pages and cover the flow in a chat test.

Routes for listing, searching and checking what fits the open project

- GET /api/library/shelves
- GET /api/library/shelves/search
- GET /api/library/shelves/fit/{project_id}

Values over the years and by region remain open. Each needs shorter answers
before it can be added as another action of this tool.

- GET /api/library/shelves/{entry_id}/years
- GET /api/library/regions/{technology}

Listing, search and fit must be live before the Library pages are switched on.
