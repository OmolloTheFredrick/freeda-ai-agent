# 0174: persist posting descriptions and score from them

- Date: 2026-12-07
- Status: confirmed
- Source: CA7 follow-up; `freeda_core.career.{store,link,daily,inbox}`

## Question
Where should a posting's description come from, and how do we re-score a posting
later without fetching it again?

## Finding
- The store had no body column, so scoring saw only title/company/location
  (`daily._score_blocking`) and the reasons were thin.
- `exa_fetch` returns clean Markdown and survives bot walls; plain HTTP is fine
  for `og:`/JSON-LD metadata.
- Re-scoring after a threshold or preference change would otherwise re-fetch
  every posting (cost and drift).

## Consequence
- Add a `description` column to `jobs` (migrated in place with `ALTER TABLE`);
  `upsert` stores the description and keeps it on an existing row.
- `link` fetches the description with the Exa fetch tool and keeps plain HTTP for
  metadata; `daily` scores from the stored description; `career_jobs rescore`
  re-scores stored postings with no fetch.
- The inbox is wired into `daily.run` behind `FREEDA_CAREER_EMAIL` (default off);
  email leads persist their body snippet as the description.
- Verified live: the Canonical description (5,708 chars) was persisted and
  re-scored to **63** (`briefed`) with no fetch. Commit `d731e33`.