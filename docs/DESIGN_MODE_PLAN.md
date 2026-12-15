# Design Mode + Canva (implementation plan)

- Date: 2026-12-15 · Revision **0.1 (proposal for review)** · Owner: Fred
- **Status: proposed — nothing built.** This is a grounded re-work of an external draft
  ("Design Mode with Canva") that named the assistant Cora and made several claims
  about the repo that the code does not support; the corrections are in §4.
- Basis: the owner asked for a **design mode that uses Canva** so Freeda can open,
  edit and export her Canva files. Canva is v1; other design tools come later.
- Companion documents: `docs/TOOLS.md` (tool registry), `freeda.modes.json`
  (modes/tiers/tool lists), `context.py` (`MODE_TOOL_NAMES` / `MODE_LABELS` /
  `reload_tool_config`), `agent.py` (tool registration), `approvals.py`
  (`request_approval`), `freeda_core/policy.py` (`SIDE_EFFECT_PATTERNS`),
  `gmail_client.py` (the OAuth precedent), `m365_session.py` + `mcp_stdio.py` (the
  MCP precedent), `docs/CALENDAR_PLAN.md` (the external-source template).
- Authority: this plan overrides nothing. Where it disagrees with the code, the
  **code wins** — verify and record the finding in `docs/decisions/`.

## 1. Goal

Add a **`design` mode** in which Freeda can, against the owner's **Canva** account:

1. **Read** her designs (list, get metadata, thumbnails/edit links).
2. **Create from a brand template** and **autofill** it with content.
3. **Upload** assets (local file or URL).
4. **Export** a design to a file (PDF/PNG/etc.).

Reads are immediate. **Every write and every export goes through an approval card.**
The mode is owner-only, read-only-metadata in prompts, and behind a flag.

## 2. Success criteria

1. `design` appears as a selectable mode with a small, curated toolset.
2. In design mode, `canva` can list/get the owner's designs (read-only, no card).
3. `canva` can autofill a brand template and export it — each gated by an approval
   card whose buttons are "Create"/"Export" and "Cancel".
4. A background or unattended run **never** opens a card (jobs propose).
5. Flag off → the tool is not registered and every mode is unchanged (regression test).
6. Tests use a scripted fake Canva client; no live call in the suite.

## 3. What already exists (verified against the code)

- **Modes are configuration, not code.** `freeda.modes.json` (repo root) owns modes,
  tiers and per-mode tool lists; `context.py` loads it (`MODES_CONFIG_NAME`,
  `reload_tool_config()`, `MODE_TOOL_NAMES`, `MODE_LABELS`, `VALID_MODES`). Today's
  modes: `chat, plan, work, research, review, guest, ambient, terminal, code, voice`
  (`freeda.modes.json`). **There is no `design` mode.** `DEFAULT_MODE_TOOL_NAMES` /
  `DEFAULT_MODE_LABELS` in `context.py` are the fallback when the file is absent.
- **Tools are registered in `agent.py`.** A tool is created and appended to the
  ordered tool list (often flag-gated, e.g. `if <env>: ordered.append(Tool())`); a mode
  only sees the tools in its allowlist (`work` = `None` = all). `BaseTool` is imported
  from `pyclaw.agents.tools.file_tools`; `CalendarTool`, `TaskPlannerTool`, etc. are
  the templates.
- **Approvals.** `approvals.request_approval(*, title, message, code, meta, question,
  approve_label, deny_label, kind, options, fields, timeout) -> ApprovalDecision`;
  `.approved` / `.reason` / `.option` / `.answers`, truthy when approved. Existing
  tools call it off the event loop:
  `await asyncio.to_thread(approvals.request_approval, ...)` (see
  `calendar_tools._approve`). The broker **denies when there is no UI and no TTY**.
- **Side-effect classification.** `freeda_core/policy.py` has `SIDE_EFFECT_PATTERNS`
  (fnmatch, case-insensitive) and `is_side_effect(tool)`; read-only modes
  (`research`, `review`) are blocked from acting even if a tool leaks into their list.
- **OAuth precedent.** `gmail_client.py`: installed-app OAuth, token at
  `~/.freeda/gmail_token.json` (0600), a **per-surface scope check**, `ReauthRequired`
  with a user-facing hint, a service built once per process with a bounded HTTP
  timeout. `google_calendar.py` layers a read API on top.
- **MCP precedent.** `mcp_stdio.py` + `m365_session.py` wrap the `office-connect`
  MCP server. **There is no `opencode.json` in the repo**, so the draft's
  "add the Canva MCP server to `opencode.json`" has no home.
- **Dependencies.** `requests` is pinned (`requests==2.34.2`); no new runtime
  dependency is needed for a REST client.
- **No Canva code exists.** `grep` finds no `canva`/`canvas_tool` implementation, and
  `canvas_tool.py` does not exist.

## 4. Corrections to the external draft

| Draft claim | Repo truth / correction |
| --- | --- |
| The assistant is "Cora" | The assistant is **Freeda**. |
| "Add a new mode to `context.py`" | Modes come from **`freeda.modes.json`**; `context.py` holds defaults + the loader. Add `design` to the JSON, mirror it in `DEFAULT_MODE_TOOL_NAMES`/`DEFAULT_MODE_LABELS`, and update `tests/test_modes_config.py`. |
| `approvals.request_approval(options=[("approve","Export"),("deny","Cancel")])` then `decision.approved` | Keyword-only call; `options` is `[{"id","label"}]`; approve/deny buttons are `approve_label`/`deny_label`; it is **sync** and should be called with `asyncio.to_thread` (as `calendar_tools._approve` does). Returns `.approved`/`.reason`/`.option`. |
| `POST /v1/designs/{id}/exports` | The Connect API exports with **`POST /v1/exports`** (design id in the body) and polls **`GET /v1/exports/{exportId}`**. |
| "Create from template" via `/autofills` | Autofill is **`POST /v1/autofills`** + **`GET /v1/autofills/{jobId}`** (async job). Creating a design is **`POST /v1/designs`** (preset/custom; copy/from-brand-template are preview). |
| Upload asset | **`POST /v1/asset-uploads`** (+ `GET /v1/asset-uploads/{jobId}`) and **`POST /v1/url-asset-uploads`**. |
| "Put the Canva MCP server in `opencode.json` (Code mode)" | No `opencode.json`; MCPs are wrapped via `mcp_stdio.py`/`m365_session.py`. The existence/terms of a Canva MCP server are **UNKNOWN** (not verified). Use the REST API. |
| "Do not skip the approval on export" | Correct — and extend it to **every** write (autofill, create, upload, export). |
| "Every export or share must go through `approvals.py`" | Correct, and **jobs propose, never ask**: an unattended run must not open a card. |

## 5. Design

### 5.1 The `design` mode

- Add `design` to **`freeda.modes.json`**: `label: "Design Mode"`, `tier: "think"`
  (open decision), and a small `tools` allowlist: `switch_mode`, `canva`, and a
  read/brief subset copied from the `chat` mode (`read`, `ls`, `grep`, `find`,
  `simple_web_search`/`exa_search`/`exa_fetch`, `memory_search`, `remember`,
  `recall`, `working_memory_*`, `list_all_tools`).
- Mirror it in `context.py` (`DEFAULT_MODE_TOOL_NAMES["design"]`,
  `DEFAULT_MODE_LABELS["design"]`) so it exists without the JSON; update
  `tests/test_modes_config.py`.
- Add `"canva"` to `SIDE_EFFECT_PATTERNS` (and/or `"canva_*"`, `"*_export"`) so the
  read-only modes can never reach it.
- Flag: **`FREEDA_CANVA`** (default off). Off → `CanvaTool` is not registered, so
  every mode is unchanged.

### 5.2 `canva_client.py` (read layer + auth), mirroring `gmail_client.py`

- One-time **`canva_auth.py`**: OAuth 2.0 **authorization code + PKCE**, browser to
  the Canva authorize URL, localhost callback, then `POST /v1/oauth/token` (Basic
  auth with client id/secret). Save to **`~/.freeda/canva/token.json` (0600)**.
- Access tokens are short-lived (Canva's response carries `expires_in`, currently
  ~4 hours) and refresh returns a **new refresh token**; persist the rotated token.
- `canva_configured()` / `canva_setup_hint()` / `ReauthRequired` per the Gmail
  pattern; a `_scopes_ok()` check against the token's recorded `scope` (the token
  response includes the granted scopes).
- Client functions, all bounded (`requests` timeout) and **never raising** at the
  tool boundary: `list_designs`, `get_design`, `get_brand_template`,
  `autofill(template_id, data)` (submit + poll the job), `create_design`,
  `upload_asset` (binary and URL), `export(design_id, format)` (submit + poll),
  `download(url, dest)`.
- Endpoints (Canva Connect API, verified): `POST /v1/oauth/token`, `POST /v1/designs`,
  `POST /v1/autofills` / `GET /v1/autofills/{jobId}`, `POST /v1/asset-uploads` /
  `GET /v1/asset-uploads/{jobId}`, `POST /v1/url-asset-uploads`, `POST /v1/exports` /
  `GET /v1/exports/{exportId}`. Exact scopes are granted in the Developer Portal and
  echoed on the token (the docs example is
  `asset:read design:meta:read design:permission:read folder:read`).

### 5.3 `canva_tool.py` (`name="canva"`)

- Actions: `status`, `list_designs`, `get_design`, `list_brand_templates`,
  `get_brand_template`, `autofill`, `create_design`, `upload_asset`, `export`,
  `download_export`.
- **Immediate (read):** `status`, `list_designs`, `get_design`, `list_brand_templates`,
  `get_brand_template`.
- **Card-gated (write/export):** `autofill`, `create_design`, `upload_asset`,
  `export`, `download_export` — each calls
  `await asyncio.to_thread(approvals.request_approval, title=..., message=..., kind="canva", approve_label=..., deny_label="Cancel", meta=[...])`.
  The card summarises the action and design/template id; **never** puts secrets or
  full design content in the card.
- Return a job id + download URL for `export`; `download_export` fetches to a bounded
  destination (proposed `~/Downloads`).

### 5.4 Registration and surfaces

- `agent.py`: `if os.environ.get("FREEDA_CANVA") ...: ordered.append(CanvaTool())`.
- `freeda.modes.json`: `design` allowlist (above). `work` (= all tools) sees `canva`
  automatically; `research`/`review` stay blocked by policy.
- `docs/TOOLS.md`: one entry (what it does, gate, tests, UNKNOWN).
- Optional later: a Home "Designs" widget (not in v1).

### 5.5 Privacy, taint, approvals

- **Owner-only.** Canva content is external → **taint**: a design read cannot commit
  to memory or self; it may only propose.
- **Secrets:** client secret and token live outside the repo (0600); never printed,
  logged, committed, or put in audit rows / cards / `meta`. Audit by id and counts.
- **Jobs propose, don't ask:** no background export; only a live turn opens a card.
- **Narrowing only:** a sub-agent's grant is the intersection with the design tier;
  it can never widen it.
- **No self-escalation:** nothing the tool does edits policy, grants or provider
  config; those stay in owner CLI or a card.

### 5.6 Phases

- **DM1** — `canva_client.py` + `canva_auth.py` + scope check; scripted-fake tests (no
  live call).
- **DM2** — `canva_tool.py` read actions + flag-gated registration + flag-off
  regression.
- **DM3** — write/export actions behind approvals + tests.
- **DM4** — the `design` mode (`freeda.modes.json`, `context.py` defaults, policy,
  mode tests).
- **DM5** — docs (TOOLS.md, decision, CHANGELOG) and the **owner's live step**:
  register the Canva app, set scopes/redirect, `python canva_auth.py`,
  `FREEDA_CANVA=1`, then one live `list_designs`.
- **Track ID is UNKNOWN.** The master plan has no design phase (W0–W16); do not
  invent a scheme. Propose the owner assign it to a W phase (e.g. a new W17) or
  approve a `DM` track.

### 5.7 Open decisions (owner)

1. **Tier:** `think`, `main`, or `fast` for design mode?
2. **v1 scope:** read + autofill + export only, or also `create_design` (presets) and
   asset upload?
3. **Export destination:** auto-download to `~/Downloads`, or return the download URL
   only?
4. **Templates:** the owner's brand templates (autofill), free-form presets, or both?
5. **Surface:** chat-only v1, or a Home "Designs" widget too?
6. **App type:** confirm the Canva app is a public/private user app (PKCE), not a
   service app.

## 6. Risks and UNKNOWNs

- **Canva app registration** (scopes, redirect URI, and whether brand-template
  autofill / create-from-template are enabled for the account — some are preview
  features) is **UNKNOWN** until the owner registers the app.
- **Canva MCP server** (existence, auth, terms) is **UNKNOWN**; not used here.
- **Exact write-scope names** — verify in the Developer Portal; the token's `scope`
  records what was granted.
- **Quota / credits** (`quota_exceeded`, `credit_quota_exceeded`,
  `credit_quota_cooldown` in the API errors) — treat as errors, not retries.
- **Token refresh:** short access tokens (~4 h) and **rotating** refresh tokens; a
  failed refresh must surface a reconnect hint, not a raw error.
- **Large exports / downloads** — bound size and time; never block the UI thread.
- **Taint laundering** — never summarise a design into memory or a sub-agent grant.

## 7. How to verify (planned)

```
python canva_auth.py                       # one-time consent, writes the 0600 token
PYTHONPATH=. .venv/bin/python -m pytest tests/test_canva.py -q
```
Then with `FREEDA_CANVA=1`, in design mode: `canva action=list_designs` lists the
owner's designs; an `autofill`/`export` raises one approval card; flag off → the tool
is absent and every mode is unchanged.

## 8. What this is not

Not a Canva **Apps SDK** in-Canva app, not an MCP server bolted into code mode, not
auto-publishing or sharing, and not a background design pipeline. It does not write
back to Canva without an approval card.