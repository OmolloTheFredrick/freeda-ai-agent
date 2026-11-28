# 0094: the GitHub app's "gh returned something unreadable"

- Date: 2026-11-28
- Status: confirmed
- Source: owner — "github.py isnt working. Something about gh response being
  unreadable?"

## Question
The owner saw `github.py` fail with a message about an unreadable `gh`
response. Was the shared GitHub layer (`gitkit.GitHub`) returning non-JSON, and
how should it handle output that is not JSON?

## Finding
- The only place that phrase came from was `gitkit.GitHub._json`, which parsed
  every JSON-shaped `gh` call (`gitkit.py:471`).
- On this machine the layer is healthy: `gh` is 2.97.0 and signed in
  (`gh auth status` → account, scopes `gist`, `read:org`, `repo`, `workflow`),
  and every `_json` read succeeds — `repo`, `repos`, `prs`, `issues`, `runs`,
  `pr`, `issue`, `pr_diff` all returned parsed data for
  `OmolloTheFredrick/freeda-ai-agent` and `cli/cli`. `tests/test_git_apps.py`
  passes (7/7) and the app launches and stays up (observed once, then closed).
- So the failure was not reproduced. Two residual weaknesses remained in the
  path: a leading UTF-8 BOM (valid `gh` output that `json.loads` rejects) and
  whitespace-only output (would raise rather than read as empty).

## Decision
Harden `_json` only. Strip a leading BOM and surrounding whitespace, treat
blank output as `None`, and — if parsing still fails — report the parser's
message plus the first 120 bytes instead of the bare "unreadable".
No call signatures or return values change.

## Consequence
- `gitkit.py:471` `_json` is the one change; the IDE and GitHub app share it, so
  both benefit. Suite stays **994 passed** (verified 2026-11-28).
- The owner can still run the app exactly as documented: `python github.py` (or
  `app open github` behind `FREEDA_APP_TOOL`); the app logs to
  `~/.freeda/logs/github.log` when started through the registry.
