# 0011: aimemory cannot hold memory metadata (build `mem`)

- Date: 2026-11-22
- Status: accepted
- Source: memory-tiers plan §2.1 (tiers doc VERIFY)

## Question
Can the existing aimemory MCP store (`./recall/aimemory.db`) hold the typed,
scoped, ranked long-term memory the tiers doc describes, or must we build a new
store?

## Finding
aimemory 1.7.0's schema is only:

```
memories(id INTEGER PK, content TEXT, tags TEXT DEFAULT '[]' /* JSON */,
         source TEXT, created_at TEXT, updated_at TEXT)
memories_fts(content, tags, source, content='memories', content_rowid='id')
```

`save_memory(content, tags, source)` and `search_memories(query, limit)` take no
other fields (`freeda_memory.py` spawns the MCP server). There is **no place**
for `kind`, `scope`, `status`, `confidence`, `salience`, `use_count`,
`last_used`, `expires` or `superseded_by`.

## Decision
Build the `mem` store per-principal beside `archive.db` (plan §4.1), migrate
aimemory rows in as `kind='fact'`, `status='active'`, and keep
`memory_add`/`memory_search` as logged aliases for one release. Schema and
migration land in M2.

## Consequence
M2 owns the store and migration; M0/M1 do not touch aimemory. The alias keeps
old callers resolving while the new store becomes the source of truth.
