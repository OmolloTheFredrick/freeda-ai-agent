# 0054: One folder is one project row, with every id

- Date: 2026-11-25
- Status: accepted
- Source: a phone session drawer that showed "Encountered two children with the same key" on a live turn's return

## Question

Opening the phone's Projects tab raised a React error, "Encountered two children
with the same key, `/Users/fredomollo/Documents/ThreeJs/demo`"
(`SessionDrawer.tsx:166`, `key={p.path}`). Why does one folder appear twice?

## Finding

OpenCode's `/api/project` returns a folder more than once when it was opened both
as a git project and as a bare directory: two ids, the same `canonical` path, and
`vcs` on only one of them. Confirmed live against the running service — one
`ThreeJs/demo` folder, ids `0e6c09b1...` (`vcs: git`) and `156eee44...` (no vcs).

`_OpenCodeProjectService._normalise_projects` (`workspace.py`) kept one row per
OpenCode project, so both survived; `mobile_bridge.list_projects` only de-duped
the folders it *appended* from Freeda's code settings, never the service rows
among themselves. The phone mapped each row to `key={p.path}`, so the shared path
produced a duplicate key. The desktop sidebar rendered both rows too, without the
React error because it uses `innerHTML`.

## Consequence

Fold rows by real path everywhere, and keep every id so no session is lost:

- `_normalise_projects` groups by `os.path.realpath(path)`. The row keeps `id`
  (the first id) and a new `ids` list of all of them; it prefers the first real
  `name` and the first non-empty `vcs`.
- `_normalise_sessions` accepts one id or a comma-joined list, so a folded folder
  lists the sessions of every id it carries.
- `mobile_bridge.list_projects` folds by real path and passes `ids` through;
  `project_sessions` takes an `ids` parameter and asks for all of them.
- The desktop sidebar keeps a `projectIds` map and asks for all ids, so folding
  does not hide sessions there either.
- The phone asks for `ids` (`gateway.ts`) and keys each row by `${path}#${id}`.

`tests/test_project_dedupe.py` pins the fold, the id list, the multi-id session
filter, and the bridge's use of `ids`.
