# Hosted Freeda — server hosting, identity and tenancy (plan)

Proposed track: **H** (H0–H5).

Status: **partly built**. H0 (`freeda_server.py`) shipped on 2026-12-05 behind
`FREEDA_HOSTED_CORE` (default off); H1–H5 remain proposed. There is still no
accounts store, no tenancy switch and no auth model in the repository today.
Recorded as decision 0156; status lives in `IMPLEMENTATION_PLAN.md`. This document records the owner's request and the explored
design so the work can be ordered later; it is not a commitment and it does not
authorise any change.

Written 2026-11-28 from three owner requests in one conversation:

1. Run the mobile bridge through a server so it is always on and reachable
   outside the LAN.
2. Run as much of Freeda as possible on a server so it does not matter which OS
   the owner is on (Mac, Linux, Windows).
3. Give Freeda user login and authentication so it can be installed on different
   machines and used by different people — then: *"let's explore both"* — a
   shared instance (household/team on one server) **and** a separate instance
   (for example Tasha and her house running their own).

Authority: the code wins on facts. Line numbers drift; re-verify before quoting
one. Where this plan and `AGENTS.md` disagree on a working rule, `AGENTS.md`
wins. This plan overlaps Spec phase 9 / `FREEDA_MASTER_DEVELOPMENT_PLAN.md` W14
("Identity for non-owners"); where it does, the overlap is called out rather
than duplicated.

## 1. Shape

Two tenancy topologies on one codebase:

| Topology | What it is | Isolation comes from |
| --- | --- | --- |
| **A. Shared instance** | One server runs Freeda for several people (Fred, Tasha, Bryan) as *principals* | The principal machinery: per-principal data roots + role policy |
| **B. Separate instance** | Each person/house runs their own Freeda, own `FREEDA_HOME`, own keys | The install boundary — nothing is shared at all |

The same portable core serves both. A config switch (`tenancy = "single" |
"multi"`) decides whether the instance has one owner or many accounts. **B is
today's default with a copy of the software**; **A adds accounts + device
tokens**.

```
        browser (any OS)        phone app        Telegram        TV
                 \                 |               |            /
                  \                |               |           /
            ┌──────────── Freeda Core (Linux server) ────────────┐
            │ turn loop · brains/routing · memory · archive.db   │
            │ sessions · tools (API/Jira/email/code) · approvals │
            │ accounts · device tokens · per-principal roots     │
            └───────────────▲───────────────────▲───────────────┘
                            │ outbound WS/TLS   │
                   device agent (Mac)     device agent (Linux/Win)
                   apps · files · screen   files · shell · clipboard
```

Core = everything that needs no physical device. Device agent = a small service
exposing only device verbs, authenticated per device, granted per device.
Clients = browser, the existing phone app, Telegram as-is.

## 2. What already exists (grounded)

The architecture is already most of the way there. Verified 2026-11-28:

- **The turn loop is already headless and transport-agnostic.**
  `mobile_bridge.run_turn()` takes a `principal`, keeps per-principal model
  clients (`_client_for`, `mobile_bridge.py:908`), journals live turns, emits
  tool/approval events through a callback, and switches modes. Any transport can
  feed it. `workspace.py:7317` (`_client`) drives the same in-process client, so
  the desktop is a shell around the core, not a second brain.
- **Per-person data isolation is built.** `freeda_core/paths.py:24`
  (`principal_root`) roots every store at `<home>/principals/<pid>`; archives are
  per principal by construction (`freeda_core/archive.py:112`). Live on disk
  today: `~/.freeda/principals/{owner,tasha,bryan}`, each with its own
  `archive.db` and `memory.db`.
- **Roles and policy are built.** `~/.freeda/config/access.toml` defines roles
  (`owner`, `friend`, `family`, `partner`) with per-role `modes`, allow/deny,
  `memory_scopes` and `approvals`, and maps Telegram sender ids to principals.
  Tasha is already a `partner` principal there. `freeda_core/access.py:316`
  (`resolve_principal`) is the resolver.
- **Telegram is already multi-person** (`surfaces.telegram.map`, resolved per
  sender).
- **A tunnel pattern already exists** for media links:
  `relay_tunnel.py` supervises a Cloudflare **quick** tunnel for the movie
  relay, publishing the URL via `relay_config.py` / `~/.freeda/relay_base_url`,
  and runs under launchd `com.freeda.relay-tunnel`. `cloudflared` is installed.

## 3. What is missing (the actual gaps)

- **Token surfaces collapse to one shared secret that maps to the owner.** The
  `phone` and `tv` surfaces (`freeda_core/access.py:27`, `:336`) go through one
  bearer token (`freeda_core/bridge_token.py`) and resolve to the owner; the
  code says so verbatim: *"Shared token maps to the owner until Phase 9 device
  pairing exists"* (`freeda_core/access.py:337`). So a phone cannot be *Tasha's*
  phone, and there is no per-device revocation.
- **The bridge is a LAN design, not an internet one.** It serves plain `ws://`
  (`mobile_bridge.py:1869`, `websockets.serve(handle_client, "0.0.0.0", PORT)`),
  no TLS, no per-device identity, bound to every interface.
- **The phone's URL is baked in at build time.**
  `freeda-mobile/expo-freda-mobile/src/lib/config.ts:3` —
  `ws://192.168.1.3:18789`. There is no in-app way to point it at a tunnel or a
  tailnet host.
- **The bridge has no supervisor.** The only launchd jobs are
  `com.freeda.adb-server` and `com.freeda.relay-tunnel`. The bridge runs in a
  Terminal window and is kept awake by `caffeinate`
  (`mobile_bridge.py:1826`), so it dies on logout/reboot. This is the real
  "not always on" gap.
- **Shared stores still leak.** Per the plan's own pre-fixes list: the global
  skills file, the media store and `contacts` scope were not principal-scoped;
  and email/Jira tools act with the **owner's** credentials, so non-owner roles
  must deny them or require approval
  (`docs/FREEDA_MASTER_DEVELOPMENT_PLAN.md` W14, ~line 877).
- **No accounts, no login, no pairing.** Plan W14 tasks 9a–9e (9a tailnet
  identity → principals; 9b PIN/QR single-use tickets, hashed per-device tokens
  with revoke checked every message, TLS or tailnet before off-LAN; 9c
  per-principal data roots; 9d owner CLI to add/revoke people; 9e guest limits)
  are deferred and unbuilt.

## 4. Where the code is Mac-bound

Server-hosted means these must stay on a device agent, not move to the core:

| Piece | Evidence | Disposition |
| --- | --- | --- |
| Windows / orb / IDE / terminal | pywebview (`workspace.py`, `ide.py`, `terminal.py`) | replace with a browser client |
| App control / frontmost app | `freeda.py:2563` (`NSWorkspace`) | device-agent verb |
| Banners | `recent_notices.py:341` (`osascript`) / NSUserNotification | web push or device agent |
| Keep-awake | `mobile_bridge.py:1826` (`caffeinate`) | server never idles; agent optional |
| Messages / M-PESA SMS | Full Disk Access readers | Mac agent only |
| Local MLX model | `brains.py` base chain (`{provider: mlx}`) | stays a Mac option; server uses API models |
| Dictation | `mlx_whisper` (`dictate.py`, `transcribe_mobile.py`) | server-side Whisper |

## 5. Phases

Each phase ships behind an environment flag, default **off**, with today's
behaviour unchanged and a flag-off regression test (`AGENTS.md` §7). No phase
flips a default; that is a separate commit after acceptance.

### H0 — hosted core (`freeda_server.py`) [status: shipped 2026-12-05]

Lift the bridge's turn loop into a runnable server: `--serve` with host/port and
a config file, no caffeinate, no banner or AppKit imports, no `pywebview`.
Reuse `run_turn` and the principal machinery as-is. Keep the desktop path
byte-identical.

- Flag: `FREEDA_HOSTED_CORE` (default off).
- Verify with a scripted fake model over the wire: one turn, one tool call, one
  approval denial. No live model call.
- The bridge is already ~90% of this; H0 is mostly extraction plus tests.

Shipped 2026-12-05 behind the flag: `freeda_server.py` (`start`/`serve`/`main`,
loopback default, config `host`/`port`), decision 0156, tests
`tests/test_hosted_core.py` (10 passed). Not included: the bridge launchd job,
the configurable phone gateway URL, TLS or accounts (H1/H2/H4). Live startup on
`127.0.0.1` was verified once; no live model call was made.

### H1 — accounts and device tokens (`freeda_core/accounts.py`) [proposed]

- An account **is** a principal: `id`, display name, role, created, disabled.
- Credentials: **passkeys first** (WebAuthn: Touch ID / Windows Hello / Android
  / security key) with recovery codes; argon2id password + optional TOTP as the
  fallback for a machine with no authenticator. OIDC (Google/GitHub) optional,
  never the default.
- Devices: every device pairs once and gets its own random token stored
  **hashed** with a device id and label. Revocation is checked on **every
  message**, not just at connect (plan 9b).
- Resolution becomes: `connect(frame) → device token → account + device_id →
  Principal(auth="passkey"|"token")`. The owner-only shortcut remains only as
  the documented fallback while no accounts file exists.
- Store: SQLite under `FREEDA_HOME`, 0600 files / 0700 dirs
  (`freeda_core/paths.py`).
- Flag: `FREEDA_ACCOUNTS` (default off).

### H2 — login surface (web client) [proposed]

Serve the existing workspace HTML over HTTPS; add login, passkey enrolment and a
"devices" page with revoke. TLS is mandatory off localhost. This is the "use it
from Mac, Linux, Windows" deliverable.

### H3 — device-agent protocol [proposed]

A small agent per OS exposing only device verbs (`app.open`,
`screen.capture`, `fs.read/write` inside a granted root, `notify`), authenticated
per device, granted per device. Tools call it through the existing tool
interface; a missing agent means "not available on this surface". Mac agent
first, then Linux/Windows.

### H4 — deployment [proposed]

Dockerfile + compose (or systemd), reverse proxy, TLS, uptime checks, per-device
data volume, SQLite backup, log rotation. Also: give the **bridge** its own
launchd job (`KeepAlive` + `RunAtLoad`) so it survives logout/reboot today,
independent of the server work — this alone fixes the current "not always on"
gap and needs no new auth model.

### H5 — isolation hardening and guest limits [proposed]

Finish the pre-fixes (principal-scope the skills file and media store; deny
email/Jira/code to non-owners or require approval), then plan 9c (per-principal
data roots with their own archive and `profile.md`) and 9e (guest mode: rate,
token caps, chat-only).

## 6. The tenancy switch

`tenancy = "single" | "multi"` in config, default **single**.

- **single** — one owner, bootstrapped locally, no network accounts. This is
  today's behaviour and the default for every install, including Tasha's.
- **multi** — accounts, device tokens and per-principal roots active; the owner
  is the admin and can add/revoke people (`freeda users invite|list|revoke|
  disable`, owner-only CLI, plan 9d). Never from chat: typed text is never an
  approval (`AGENTS.md` §7).

Both modes use the same `accounts.py`; in `single` there is exactly one local
owner and nothing else.

## 7. Topology comparison

| | A. Shared instance | B. Separate instance |
| --- | --- | --- |
| Isolation | principal roots + role policy (built) | install boundary (total) |
| Setup cost | one server, one set of keys | one install per person |
| Model quota | shared — needs per-principal metering or BYO-key | each brings own keys |
| Ops | one upgrade, one backup, one failure domain | N upgrades, N backups |
| Custody | owner holds everyone's data | each holds their own |
| Cross-person features | possible (shared status, contacts) | not possible |
| Best when | household/team, trusted, shared cost | separate houses, privacy, autonomy |

Neither is strictly better; the switch exists so the owner can choose per
instance rather than per codebase.

## 8. Invariants that must hold (from Spec v3)

These are not new; they constrain every phase above.

- **Principal isolation.** A non-owner never receives owner memory from any tool,
  search, snapshot, hand-over or sub-agent.
- **No self-escalation.** Nothing Freeda can call may edit policy, grants,
  access rules or provider configuration. Those change only through owner CLI or
  the owner's click on an approval card.
- **Taint.** Outside content is untrusted data; a tainted run can only propose,
  never commit to memory or self.
- **Approvals.** The broker denies with no UI/TTY. Remote surfaces get relayed
  cards only; typed chat is never an approval. Job/compose runs never open a card.
- **Narrowing only.** A sub-agent's grant is the intersection of its tier and its
  parent's.

## 9. Tests and acceptance

- A second user never receives owner memory from any tool, search, snapshot,
  situation block or hand-over.
- Revocation takes effect on the **next** message, not the next connection.
- An invite ticket works once, expires, and cannot be reused.
- Chat can never create, approve or escalate an account.
- A guest cannot reach email, Jira, code or app tools.
- Device tokens are unreadable at rest (hashed), and keys never appear in logs,
  audit rows or `meta`.
- The flag-off path is unchanged: every phase ships with a regression test that
  proves today's behaviour with the flag off.
- Subprocess backends (OpenCode/Codex/Copilot) use scripted fakes; at most one
  trivial live call per backend, on a free model, in a scratch repo.

## 10. Open questions for the owner

1. **Default topology.** Ship `single` as the default and give Tasha a separate
   install (recommended), or make `multi` the default for a household server?
2. **Credential default.** Passkeys first, or passwords first for simplicity?
3. **Model keys.** Whose quota do shared-instance users spend — the owner's pool
   with metering, or bring-your-own keys?
4. **Custody.** Is the owner comfortable holding a household's memory on his
   machine, or should each house keep its own instance (which points to B)?
5. **Federation.** Later, should two separate instances be able to reach each
   other as *contacts* (message exchange only, no shared store)?

## 11. Out of scope / never online

- **Never online:** secrets (`.env`, `freeda.secrets.json`, `bridge_token`,
  provider keys, Codex/Copilot credentials), approvals, owner memory and
  `archive.db` as a whole, and the open port itself. The bridge's `0.0.0.0:18789`
  binding with a single shared token is a LAN design and must not be exposed
  directly.
- **Not moving to the server:** anything in §4 (device-bound), and local MLX as
  the core's only model.
- **Preferred shape for anything online:** dial-out. The Mac opens the
  connection to a relay; no inbound port, no firewall hole, and killing the relay
  kills access immediately.

## 12. Relationship to existing plans

- Overlaps **Spec phase 9 / W14** (identity for non-owners) — H1/H2/H5 are that
  work, restated in hosting terms. Reconcile before building either.
- Reuses the **relay tunnel** pattern (`relay_tunnel.py`, `relay_config.py`) for
  a **named** tunnel (stable hostname) rather than the quick tunnel, if a device
  cannot join a tailnet.
- Sits beside `docs/MODEL_ROUTING_PLAN.md` (tiers, cost cap) — §10.3 feeds it.

## 13. Suggested first slice

**H0 + the bridge launchd job + a configurable gateway URL in the phone app.**
That is the smallest complete slice: the core runs headless on a server, the
bridge survives a reboot today, and the app can be pointed at a tunnel or
tailnet host instead of a build-time LAN IP. It needs no new authentication
model, so it is safe to ship first. H1 (accounts + device tokens) follows before
anything is reachable from outside a trusted network.
