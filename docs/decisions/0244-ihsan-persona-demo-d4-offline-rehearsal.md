# 0244 — D4 offline rehearsal boundary and observed result

- Date: 2026-12-21
- Status: confirmed
- Source: D4 owner request to proceed with the selected offline rehearsal defaults

## Question

Can D4 verify the D1 journey and D2 standalone dashboard repeatably without touching normal demo state or invoking live integrations, and what counts as verified rehearsal evidence?

## Finding

- A new disposable `FREEDA_HOME` under the approved OpenCode temp directory was used; the journey CLI ran twice with `FREEDA_IHSAN_DEMO`, `FREEDA_IHSAN_DEMO_LIVE` and `FREEDA_IHSAN_DEMO_MODEL` unset.
- The two normalized scenario projections were identical. The journey remained `incomplete`, contained three persona events, and identified the Mogadishu cold-storage fixture. Observed command timings: 0.159 s and 0.118 s; dashboard generation: 0.062 s. These are machine timings, not presenter timings.
- The standalone dashboard was generated and opened once. Its saved HTML and mode were checked: project fragment link/detail, three persona labels, synthetic/claim labels, pending review state, separate water/fraud scenarios, no script/external URL, and mode `0600` were present. No screenshot/pixel inspection was performed; visual rendering beyond the HTML structure is UNKNOWN.
- No live mailbox, model, advisor, approval card, external send, workspace or bridge was used. The temporary rehearsal state is under the disposable D4 directory, not the repository or normal Freeda home.

## Consequence

- Record D4 as an offline smoke rehearsal, not a completed presenter/audience rehearsal. Keep actual presenter duration and audience feedback open; do not infer the planned 8–10 minute duration from CLI timings.
- Keep the browser preview available to the owner. No process restart is needed because no workspace or bridge code changed.
