# 0006: Markdown memory files — format, scopes and write policy (Phase 2)

- Date: 2026-11-22
- Status: accepted
- Source: spec v3 §5.2, §9.2, §9.3, §17.1

## Question
How are the four files shaped, what carries scope, and which writes commit
directly rather than through approval?

## Decision
- **Files**: `principals/<pid>/master.md`, `contacts.md`, `relationships.md`,
  and `global/identity.md`. `freeda_core/memory_files.py` is the only module
  that reads or writes them; every other module (identity_tools, the email
  modules) goes through it.
- **Entries**: `## Title`, then a `<!-- id: …  scope: …  updated: …  source: … -->`
  block, then a body. Scope is per entry (`owner` | `all` | `role:<name>`), and a
  loader returns only the entries the principal's `memory_scopes` allow, before
  anything reaches the model.
- **Contacts** keep the legacy `## Name` + `- key: value` record format,
  byte-for-byte, so `email_recipients` and `email_signature` produce identical
  output before and after migration. The file is owner-scoped as a whole for one
  release; per-field scope comes later if needed.
- **Write policy**: `master.md` and `contacts.md` write directly for an
  untainted owner turn and queue a proposal when tainted or non-owner;
  `relationships.md` and Freeda's self always queue (`<file>.pending.jsonl`),
  committed only on owner approval. A tainted turn can only propose — this is
  what makes an injected "update your principles" a proposal, never a write.
- **Migration** (`freeda_core.migrate_memory`): dry-run by default, backs up
  every legacy file to `backups/<timestamp>/` before writing, is idempotent
  (deterministic entry ids), and leaves the legacy files in place unless
  `--stub-legacy` is passed.

## Consequence
The later memory tiers (M0+) build on `memory_files.py`. Identity and
relationship writes are injection-resistant by construction, and the owner's
email behaviour is unchanged across the split.
