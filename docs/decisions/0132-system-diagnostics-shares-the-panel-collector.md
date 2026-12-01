# 0132: system diagnostics shares the panel's collector

- Date: 2026-12-02
- Status: accepted
- Source: owner request — "build a `system_diagnostics` tool for you to read the
  same data/collector" (Option A).

## Question

How should the model read the machine's system metrics, and should it reuse the
desktop System panel's collector or have its own?

## Finding

- The same readers were duplicated. The live copy is in `freeda.py`
  (`SYS_PAGE` at `freeda.py:410`, collectors at `freeda.py:1320-1439`,
  `sys_poll_loop` at `freeda.py:1958`). Two standalone copies exist in
  `system_widget.py:40-167` and `metrics_widget.py:35-171`; `git grep` finds no
  code reference to either — only doc mentions (`README.md:275`,
  `docs/PROJECT_ATLAS.md:167,247`, `docs/REPOCLEANUP.md:35`), which already calls
  this out: "Choose one standalone implementation or retire both."
- Building the tool on a fourth copy would drift from the panel; the panel is the
  only copy exercised in production.
- The tool is pure reads: `system_diagnostics` matches no
  `freeda_core.policy.SIDE_EFFECT_PATTERNS` (`freeda_core/policy.py:33-40`), so
  `policy.is_side_effect` is False and no approval is needed.

## Consequence

- Extract the readers into `freeda_core/sysinfo.py` and share them: the panel
  aliases them, and the new `system_diagnostics` tool (`system_tools.py`) reads a
  one-shot `snapshot()` from the same module.
- The tool ships behind `FREEDA_SYSTEM_TOOL` (default off): off means it is not
  registered, so every mode's toolset is unchanged. The panel is unaffected by the
  flag.
- The name is added to the `chat` and `plan` allowlists (in `context.py`
  `DEFAULT_MODE_TOOL_NAMES` and `freeda_tools.json`); `work`/`terminal` inherit it
  through `"*"`; `code` stays `[]`.
- The two orphaned standalone widgets are left in place (they are not live) and
  remain candidates for retirement under `docs/REPOCLEANUP.md`; the shared
  collector makes that cleanup smaller.
- Recorded in `docs/TOOLS.md` (2026-12-02 entry) and `docs/CHANGELOG.md`.
