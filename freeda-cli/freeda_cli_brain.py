"""``freeda brain`` — set and inspect Freeda's three brains.

Each brain (``base``, ``think``, ``code``) owns an ordered chain of provider
+ model candidates. The chain head is the active model:

    freeda brain                       show every brain and its chain
    freeda brain base  mlx qwen/qwen3.5-9b
    freeda brain think tokenharbor deepseek-v4.1-flash:free
    freeda brain code  tokenharbor deepseek-v4.1-flash:free
    freeda brain base  --chain mlx,tokenharbor,openrouter
    freeda brain keys  tokenharbor k1 k2 k3
    freeda brain import-pyclaw        # copy pyclaw.json keys into the secrets file
    freeda brain import-opencode      # import opencode.json ApiKeys pools
    freeda brain health [brain]       # candidate availability and cooldowns
    freeda brain reset [brain]        # clear failure cooldowns
    freeda brain prune                # drop state for candidates no longer in a chain
    freeda brain check [provider]     # validate keys; chat-probe quota only when stale (--chat forces)
    freeda brain rotate <provider>    # promote the first usable key and persist it (--next, --dry-run)

Key pools live in the git-ignored ``freeda.secrets.json`` in the workspace
(``FREEDA_SECRETS`` overrides the path); ``opencode.json`` keeps only the
single active key that code-brain rotation writes.

Setting the ``code`` brain also rewrites ``~/.config/opencode/opencode.json``
(via ``opencode_model``) so OpenCode itself runs the chosen model; that is how
the code brain "sets the model OpenCode uses".

Config lives in ``~/.freeda/config.json``; the provider key pools live in the
git-ignored ``freeda.secrets.json`` in the workspace. Both are written through
the workspace ``brains`` module so there is a single source of truth.
"""
from __future__ import annotations

import argparse
import importlib
import importlib.util
import os
import sys
import time
from pathlib import Path
from typing import Any, Optional


def _candidate_roots() -> list[Path]:
    roots: list[Path] = [
        Path(__file__).resolve().parent,          # installed package dir
        Path(__file__).resolve().parent.parent,   # workspace root
        Path.cwd(),
    ]
    for env in ("FREEDA_WORKSPACE", "FREEDA_AGENT_PATH"):
        val = os.environ.get(env)
        if val:
            p = Path(val)
            roots.append(p if p.is_dir() else p.parent)
    roots.append(Path.home() / "Documents" / "Agentic Work" / "freeda-ai")
    seen: set[str] = set()
    out: list[Path] = []
    for r in roots:
        key = str(r)
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out


def _locate_workspace() -> Optional[Path]:
    """The freeda-ai checkout (the dir holding the freeda_app package)."""
    for root in _candidate_roots():
        try:
            if (root / "app" / "freeda_app" / "runtime" / "brains.py").is_file():
                return root
        except OSError:
            continue
    return None


def _load_module(name: str) -> Optional[Any]:
    """Import a workspace module (installed copy, then by path)."""
    try:
        return importlib.import_module(name)
    except Exception:  # noqa: BLE001 - fall through to the package layout
        pass
    for sub in ("runtime", "shared", "tools", "integrations"):
        try:
            return importlib.import_module(f"freeda_app.{sub}.{name}")
        except Exception:  # noqa: BLE001 - try the next package or the path scan
            continue
    for root in _candidate_roots():
        candidate = root / f"{name}.py"
        if not candidate.is_file():
            for sub in ("runtime", "shared", "tools", "integrations"):
                packaged = root / "app" / "freeda_app" / sub / f"{name}.py"
                if packaged.is_file():
                    candidate = packaged
                    break
        if not candidate.is_file():
            continue
        spec = importlib.util.spec_from_file_location(name, candidate)
        if spec and spec.loader:
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            # The workspace modules import their neighbours (`import freeda_core`,
            # `import brains`, ...). A console script's ``sys.path[0]`` is the
            # venv's bin dir, not the checkout, so add this root while the module
            # executes or those imports fail with ModuleNotFoundError.
            root_str = str(root)
            added = root_str not in sys.path
            if added:
                sys.path.insert(0, root_str)
            try:
                spec.loader.exec_module(module)
                return module
            except Exception as exc:  # noqa: BLE001
                print(f"✗ Failed to load {candidate}: {exc}", file=sys.stderr)
                sys.modules.pop(name, None)
            finally:
                if added:
                    try:
                        sys.path.remove(root_str)
                    except ValueError:
                        pass
    return None


def _human_seconds(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    if seconds >= 3600:
        return f"{seconds // 3600}h{(seconds % 3600) // 60:02d}m"
    if seconds >= 60:
        return f"{seconds // 60}m{seconds % 60:02d}s"
    return f"{seconds}s"


def _show(brains: Any, usage: bool = True, fresh: bool = False) -> int:
    print("🧠 Freeda brains")
    print("─" * 48)
    readings: dict[str, dict[str, Any]] = {}
    fmt = None
    if usage:
        try:
            import freeda_cli_usage as fmt
            usage_candidates = [c for b in brains.BRAIN_NAMES
                                for c in brains.chain(b)]
            usage_candidates.extend(brains.tokenharbor_usage_candidates())
            readings = fmt.fetch_all(usage_candidates, refresh=fresh)
        except Exception:  # noqa: BLE001 - never let display break
            fmt, readings = None, {}
    text = False
    for brain in brains.BRAIN_NAMES:
        candidates = brains.chain(brain)
        parent = getattr(brains, "inherited_from", lambda _b: None)(brain)
        print(f"  {brain}")
        pad = "    "
        if brain == "code":
            agents = _code_agents()
            print(f"    opencode{agents['opencode']}")
            pad = "      "
        if parent:
            print(f"{pad}(inherits {parent})")
            text = True
            continue
        if not candidates:
            print(f"{pad}(unset — no model pinned)")
            text = True
        else:
            try:
                active = brains.current(brain)
                snap = brains.health(brain)
            except Exception:  # noqa: BLE001 - never let display break
                active, snap = (candidates[0] if candidates else None), {}
            for cand in candidates:
                state = snap.get(cand.id) or {}
                if not state.get("available", True):
                    marker = "✕"
                    extra = (f"  cooling {_human_seconds(state.get('cooldown_s', 0))}"
                             f" · {state.get('category', 'error')}")
                elif active is not None and cand.id == active.id:
                    marker = "●"
                    extra = ""
                else:
                    marker = "○"
                    extra = ""
                if fmt is not None:
                    extra += fmt.label(cand, readings)
                print(f"{pad}{marker} {cand.label}   {cand.base_url or '(no baseUrl)'}{extra}")
                text = True
        if brain == "code":
            print(f"    codex{agents['codex']}")
            _show_codex_accounts(usage)
            print(f"    copilot{agents['copilot']}")
            print(f"      ● copilot/{agents['copilot_model']}   {_copilot_account(usage)}")
    print()
    print("  key pools:")
    providers = {}
    for brain in brains.BRAIN_NAMES:
        for cand in brains.chain(brain):
            providers.setdefault(cand.provider, None)
    for provider in sorted(providers):
        keys = brains.provider_keys(provider)
        suffix = f"{len(keys)} key(s)" if keys else "no keys stored"
        print(f"    {provider}: {suffix}")
    accounts = _codex_account_count()
    if accounts:
        print(f"    codex: {accounts} account(s)")
    if not providers and not accounts:
        print("    (none)")
    try:
        print(f"\n  secrets: {brains.secrets_path()}")
    except Exception:  # noqa: BLE001
        pass
    print("  set with: freeda brain <name> <provider> [model]")
    print("  names:    base|think|code (core) · main|deep|fast|utility|vision (tiers)")
    print("  pools:    freeda brain import-pyclaw | import-opencode")
    print("  health:   freeda brain health [brain]")
    print("  usage:    live per key (cached 5m) · --fresh to re-read · --no-usage to skip")
    print("  clear:    freeda brain reset [brain]")
    print("  prune:    freeda brain prune")
    print("  check:    freeda brain check [provider] [--chat]")
    print("  rotate:   freeda brain rotate <provider> [--next|--key K] [--dry-run]")
    print("  codex:    freeda codex [chain|check|rotate|reset]")
    print("  copilot:  freeda copilot [--json]")
    return 0


def _show_codex_accounts(usage: bool = True) -> None:
    """The Codex code backend's account chain, shown like a brain chain."""
    ca = _load_module("codex_accounts")
    if ca is None:
        return
    try:
        rows = ca.summary()
        head = ca.pick()
    except Exception:  # noqa: BLE001 - never let display break
        return
    if not rows:
        print("      (rotation off — uses ~/.codex)")
        return
    home = str(Path.home())
    for row in rows:
        where = "~/.codex" if row["desktop"] else str(ca.homes_root() / row["alias"]).replace(home, "~", 1)
        if row["cooling_until"]:
            marker = "✕"
            extra = f"  cooling {_human_seconds(row['cooling_until'] - time.time())} · {row['reason']}"
        else:
            marker = "●" if row["alias"] == head else "○"
            extra = ""
        if usage:
            try:
                from freeda_cli_usage import codex_label
                extra += codex_label(row.get("usage") or {}, cooling=bool(row["cooling_until"]))
            except Exception:  # noqa: BLE001
                pass
        print(f"      {marker} codex/{row['alias']}   {where}{extra}")


def _code_agents() -> dict[str, str]:
    """Header suffixes for the code agents: the active one and pinned models."""
    cb = _load_module("code_backend")
    try:
        cfg = cb.settings() if cb is not None else {}
        current = cb.backend() if cb is not None else "opencode"
    except Exception:  # noqa: BLE001 - never let display break
        cfg, current = {}, "opencode"
    out = {}
    for name in ("opencode", "codex", "copilot"):
        model = str(cfg.get(f"{name}_model") or "") if name != "opencode" else ""
        bits = [f"model {model}"] if model and name == "codex" else []
        if name == current:
            bits.append("← active")
        out[name] = ("   " + " · ".join(bits)) if bits else ""
    out["copilot_model"] = str(cfg.get("copilot_model") or "auto")
    return out


def _copilot_account(usage: bool = True) -> str:
    """``login · plan`` (+ premium usage) for the gh-signed-in Copilot account.

    Falls back to the cached login/plan and reset when the live ``gh`` read is
    slow or fails, so the row is never left blank.
    """
    info = None
    try:
        from freeda_cli_copilot import account_label, fetch
        info, _ = fetch(timeout=6.0)
        label = account_label(info)
    except Exception:  # noqa: BLE001 - never let display break
        label = ""
    if not label:
        try:
            from freeda_cli_copilot import cached_account
            label = cached_account()
        except Exception:  # noqa: BLE001
            label = ""
    if usage:
        try:
            from freeda_cli_usage import copilot_label
            label += copilot_label(info)
        except Exception:  # noqa: BLE001
            pass
    return label or "GitHub Copilot"


def _codex_account_count() -> int:
    ca = _load_module("codex_accounts")
    try:
        return len(ca.aliases()) if ca is not None else 0
    except Exception:  # noqa: BLE001
        return 0


def _split_csv(value: Optional[str]) -> list[str]:
    if not value:
        return []
    return [part.strip() for part in value.split(",") if part.strip()]


def _health(brains: Any, target: Optional[str]) -> int:
    """Show candidate availability and cooldowns for one brain or all."""
    names = [target] if target else list(brains.BRAIN_NAMES)
    print("🩺 Brain health")
    print("─" * 48)
    if not getattr(brains, "BRAIN_NAMES", None):
        print("  (no brains module)")
        return 1
    any_candidate = False
    for brain in names:
        candidates = brains.chain(brain)
        print(f"  {brain}")
        if not candidates:
            print("    (unset)")
            continue
        try:
            active = brains.current(brain)
            snap = brains.health(brain)
        except Exception as exc:  # noqa: BLE001
            print(f"    ⚠ {exc}")
            continue
        for cand in candidates:
            any_candidate = True
            state = snap.get(cand.id) or {}
            if not state.get("available", True):
                print(f"    ✕ {cand.label}   cooling "
                      f"{_human_seconds(state.get('cooldown_s', 0))}"
                      f" · {state.get('category', 'error')}")
            elif active is not None and cand.id == active.id:
                print(f"    ● {cand.label}   (active)")
            else:
                print(f"    ○ {cand.label}")
    if not any_candidate:
        print("  (no candidates configured)")
    print()
    try:
        print(f"  secrets: {brains.secrets_path()}")
    except Exception:  # noqa: BLE001
        pass
    try:
        print(f"  state:   {brains._state_path()}")
    except Exception:  # noqa: BLE001
        pass
    return 0


def cmd_brain(args: argparse.Namespace) -> int:
    # Freeda resolves its git-ignored secrets file relative to the workspace, so
    # point the module at the checkout we found before importing it.
    workspace = _locate_workspace()
    if workspace is not None:
        os.environ.setdefault("FREEDA_WORKSPACE", str(workspace))
    brains = _load_module("brains")
    if brains is None:
        print("✗ Could not locate brains.py in any workspace root.", file=sys.stderr)
        return 1

    action = (getattr(args, "action", None) or "show").strip().lower()
    rest: list[str] = list(getattr(args, "rest", []) or [])

    if action in ("show", ""):
        return _show(brains, usage=not getattr(args, "no_usage", False),
                     fresh=bool(getattr(args, "fresh", False)))

    if action == "health":
        target = rest[0].lower() if rest else None
        if target and target not in brains.BRAIN_NAMES:
            print(f"✗ unknown brain {target!r}; use a known brain name "
                  f"(see `freeda brain`).",
                  file=sys.stderr)
            return 2
        return _health(brains, target)

    if action == "reset":
        target = rest[0].lower() if rest else None
        if target and target not in brains.BRAIN_NAMES:
            print(f"✗ unknown brain {target!r}; use a known brain name "
                  f"(see `freeda brain`).",
                  file=sys.stderr)
            return 2
        path = brains.reset_cooldowns(target)
        scope = target or "all brains"
        print(f"✓ cleared cooldowns for {scope} ({path})")
        return 0

    if action in ("prune", "gc"):
        try:
            removed = brains.prune_state()
        except AttributeError:
            print("✗ this brains.py has no prune_state(); nothing pruned.",
                  file=sys.stderr)
            return 2
        except Exception as exc:  # noqa: BLE001
            print(f"✗ prune failed: {exc}", file=sys.stderr)
            return 1
        total = sum(len(ids) for ids in removed.values())
        if not total:
            print("✓ no orphaned state; brain_state.json is already clean.")
            return 0
        for brain, ids in sorted(removed.items()):
            print(f"✓ {brain}: dropped {len(ids)} orphaned entr"
                  f"{'y' if len(ids) == 1 else 'ies'}")
        try:
            print(f"  state: {brains._state_path()}")
        except Exception:  # noqa: BLE001
            pass
        return 0

    if action in ("check", "verify"):
        provider = rest[0].lower() if rest else None
        model = getattr(args, "model", None)
        force_chat = bool(getattr(args, "chat", False))
        try:
            report = brains.check_keys(provider, model=model,
                                       force_chat=force_chat)
        except AttributeError:
            print("✗ this brains.py has no check_keys(); cannot verify keys.",
                  file=sys.stderr)
            return 2
        except Exception as exc:  # noqa: BLE001
            print(f"✗ check failed: {exc}", file=sys.stderr)
            return 1
        if not report:
            print("• no providers with a keysgeneral block to check.")
            return 0
        ok = True
        for name, data in report.items():
            if "error" in data:
                print(f"✗ {name}: {data['error']}")
                ok = False
                continue
            probe = "/api/v1/key" if name == "openrouter" else f"probe {data['model']}"
            print(f"🔑 {name}  ({probe} · checked {data['lastChecked']})")
            for _key, res in data["keys"]:
                extra = ""
                if res.get("quotaUntil"):
                    gate = f" ({res['gate']})" if res.get("gate") else ""
                    extra = f"  back {res['quotaUntil']}{gate}"
                elif res.get("error") and res["status"] in ("expired", "error"):
                    extra = f"  {str(res['error'])[:80]}"
                if res.get("freeLimit") is not None:
                    extra += (f"  free {res.get('freeRemaining')}/"
                              f"{res.get('freeLimit')} left")
                if res.get("chatSkipped"):
                    extra += "  (models only; quota fresh)"
                print(f"    {res['status']:15} ...{res['keyEnd']}"
                      f"  HTTP {res.get('httpStatus')}{extra}")
        return 0 if ok else 1

    if action in ("rotate", "failover"):
        provider = rest[0].lower() if rest else None
        if not provider:
            print("✗ rotate needs a provider, e.g. "
                  "`freeda brain rotate tokenharbor`.", file=sys.stderr)
            return 2
        try:
            out = brains.rotate_keys(
                provider,
                brain=getattr(args, "brain_name", None),
                key=getattr(args, "key", None),
                advance=bool(getattr(args, "next", False)),
                probe=not getattr(args, "no_probe", False),
                dry_run=bool(getattr(args, "dry_run", False)),
                model=getattr(args, "model", None),
            )
        except AttributeError:
            print("✗ this brains.py has no rotate_keys(); cannot rotate.",
                  file=sys.stderr)
            return 2
        except ValueError as exc:
            print(f"✗ {exc}", file=sys.stderr)
            return 1
        except Exception as exc:  # noqa: BLE001
            print(f"✗ rotate failed: {exc}", file=sys.stderr)
            return 1

        for end, res in out["checks"]:
            status = res.get("status", "?")
            extra = ""
            if res.get("quotaUntil"):
                extra = f"  back {res['quotaUntil']}"
            if res.get("error"):
                extra = f"  {str(res['error'])[:70]}"
            mark = "  <- lead" if end == out["chosen"] else ""
            print(f"    {status:15} ...{end[-6:]}{extra}{mark}")
        print(f"🔄 {out['provider']}  order: "
              + " -> ".join(f"...{e}" for e in out["orderEnds"]))
        print(f"   lead: ...{out['chosenEnd']}")
        if out.get("brains"):
            print(f"   cooldowns cleared: {', '.join(out['brains'])}")
        if out.get("dryRun"):
            print("   (dry run; nothing written)")
        elif out.get("changed"):
            where = out["changed"].get("secrets") or out["changed"].get("opencode")
            print(f"   written: {where}")
        return 0

    if action in ("import-opencode", "import-open"):
        try:
            out = brains.import_opencode()
        except Exception as exc:  # noqa: BLE001
            print(f"✗ import failed: {exc}", file=sys.stderr)
            return 1
        imported = out.get("imported") or {}
        if not imported:
            print("• no ApiKeys pools found in opencode.json; nothing to import.")
            return 0
        for name, count in imported.items():
            print(f"✓ {name}: imported {count} key(s)")
        print(f"  secrets: {out.get('secrets')}")
        print(f"  opencode.json: {out.get('opencode')} (one active key kept)")
        return 0

    if action in ("import-pyclaw", "import"):
        try:
            out = brains.import_pyclaw()
        except Exception as exc:  # noqa: BLE001
            print(f"✗ import failed: {exc}", file=sys.stderr)
            return 1
        imported = out.get("imported") or {}
        if not imported:
            print("• no provider keys found in pyclaw.json; nothing to import.")
            return 0
        for name, count in imported.items():
            print(f"✓ {name}: copied {count} key(s)")
        print(f"  secrets: {out.get('secrets')}")
        return 0

    if action == "keys":
        provider = rest[0] if rest else ""
        keys = _split_csv(getattr(args, "keys", None)) or rest[1:]
        if not provider or not keys:
            print("✗ usage: freeda brain keys <provider> <key> [key ...]",
                  file=sys.stderr)
            return 2
        try:
            path = brains.set_provider_keys(provider, keys)
        except ValueError as exc:
            print(f"✗ {exc}", file=sys.stderr)
            return 2
        print(f"✓ {provider}: stored {len(keys)} key(s) in {path}")
        return 0

    if action not in brains.BRAIN_NAMES:
        print(f"✗ unknown target {action!r}; use a brain "
              f"(base|think|code|main|deep|fast|utility|vision), or health, "
              f"keys, reset, prune, check, rotate, import-pyclaw, or "
              f"import-opencode.",
              file=sys.stderr)
        return 2

    brain = action
    chain = _split_csv(getattr(args, "chain", None))
    api_key = getattr(args, "key", None)
    base_url = getattr(args, "base_url", None)

    if chain:
        model = rest[0] if rest else None
        entries = []
        for provider in chain:
            entry: dict[str, Any] = {"provider": provider}
            if model:
                entry["model"] = model
            entries.append(entry)
        path = brains.save_chain(brain, entries)
        print(f"✓ {brain} chain -> {', '.join(chain)}")
        print(f"  written: {path}")
        if brain == "code":
            _sync_code(brain, chain[0], model)
        return 0

    provider = rest[0] if rest else ""
    if not provider:
        print(f"✗ usage: freeda brain {brain} <provider> [model]", file=sys.stderr)
        return 2
    model = rest[1] if len(rest) > 1 else None
    try:
        path = brains.set_head(brain, provider, model=model, api_key=api_key,
                               base_url=base_url)
    except ValueError as exc:
        print(f"✗ {exc}", file=sys.stderr)
        return 2
    shown = f"{provider}/{model}" if model else provider
    print(f"✓ {brain} brain -> {shown}")
    print(f"  written: {path}")
    if brain == "code":
        _sync_code(brain, provider, model)
    return 0


def _sync_code(brain: str, provider: str, model: Optional[str]) -> None:
    """Mirror the code brain into OpenCode's own config."""
    om = _load_module("opencode_model")
    if om is None:
        print("  ⚠ opencode_model.py not found; skipped opencode.json sync.",
              file=sys.stderr)
        return

    # Keep OpenCode's single active key in sync with the provider's pool, so
    # the subscription key Freeda rotates between still reaches OpenCode.
    bm = _load_module("brains")
    if bm is not None:
        try:
            keys = bm.provider_keys(provider)
        except Exception:  # noqa: BLE001
            keys = []
        if keys:
            try:
                om.set_opencode_key(provider, keys[0])
                print(f"  ✓ opencode.json apiKey -> {provider}")
            except Exception as exc:  # noqa: BLE001
                print(f"  ⚠ could not set opencode.json key: {exc}", file=sys.stderr)

    if not model:
        # Let OpenCode resolve its default model; only the provider is pinned.
        print("  note: no model given; opencode.json model left unchanged.")
        return
    prefix = f"{provider}/"
    full = model if model.startswith(prefix) else f"{prefix}{model}"
    try:
        result = om.set_opencode_model(full, update_env=True)
    except Exception as exc:  # noqa: BLE001
        print(f"  ⚠ could not update opencode.json: {exc}", file=sys.stderr)
        return
    print(f"  ✓ opencode.json model -> {full} ({result.get('opencode_config')})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="freeda brain")
    parser.add_argument("action", nargs="?", default="show")
    parser.add_argument("rest", nargs="*")
    parser.add_argument("--chain", default=None)
    parser.add_argument("--key", default=None)
    parser.add_argument("--base-url", default=None)
    parser.add_argument("--keys", default=None)
    ns = parser.parse_args()
    raise SystemExit(cmd_brain(ns))
