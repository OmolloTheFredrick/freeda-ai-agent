"""``freeda brain`` — set and inspect Freeda's three brains.

Each brain (``base``, ``think``, ``code``) owns an ordered chain of provider
+ model candidates. The chain head is the active model:

    freeda brain                       show every brain and its chain
    freeda brain base  mlx qwen/qwen3.5-9b
    freeda brain think tokenharbor deepseek-v4.1-flash:free
    freeda brain code  tokenharbor deepseek-v4.1-flash:free
    freeda brain base  --chain mlx,tokenharbor,openrouter
    freeda brain keys  tokenharbor k1 k2 k3
    freeda brain reset

Setting the ``code`` brain also rewrites ``~/.config/opencode/opencode.json``
(via ``opencode_model``) so OpenCode itself runs the chosen model; that is how
the code brain "sets the model OpenCode uses".

Config lives in ``~/.freeda/config.json``; the provider key pool lives in
``~/.pyclaw/pyclaw.json``. Both are written through the workspace ``brains``
module so there is a single source of truth.
"""
from __future__ import annotations

import argparse
import importlib
import importlib.util
import os
import sys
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


def _load_module(name: str) -> Optional[Any]:
    """Import a workspace module (installed copy, then by path)."""
    try:
        return importlib.import_module(name)
    except Exception:  # noqa: BLE001 - fall through to path loading
        pass
    for root in _candidate_roots():
        candidate = root / f"{name}.py"
        if not candidate.is_file():
            continue
        spec = importlib.util.spec_from_file_location(name, candidate)
        if spec and spec.loader:
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            try:
                spec.loader.exec_module(module)
                return module
            except Exception as exc:  # noqa: BLE001
                print(f"✗ Failed to load {candidate}: {exc}", file=sys.stderr)
                sys.modules.pop(name, None)
    return None


def _show(brains: Any) -> int:
    print("🧠 Freeda brains")
    print("─" * 48)
    text = False
    for brain in brains.BRAIN_NAMES:
        candidates = brains.chain(brain)
        print(f"  {brain}")
        if not candidates:
            print("    (unset — falls back to pyclaw.json)")
            text = True
            continue
        for i, cand in enumerate(candidates):
            marker = "●" if i == 0 else "○"
            print(f"    {marker} {cand.label}   {cand.base_url or '(no baseUrl)'}")
            text = True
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
    if not providers:
        print("    (none)")
    print()
    print("  set with: freeda brain <base|think|code> <provider> [model]")
    return 0


def _split_csv(value: Optional[str]) -> list[str]:
    if not value:
        return []
    return [part.strip() for part in value.split(",") if part.strip()]


def cmd_brain(args: argparse.Namespace) -> int:
    brains = _load_module("brains")
    if brains is None:
        print("✗ Could not locate brains.py in any workspace root.", file=sys.stderr)
        return 1

    action = (getattr(args, "action", None) or "show").strip().lower()
    rest: list[str] = list(getattr(args, "rest", []) or [])

    if action in ("show", ""):
        return _show(brains)

    if action == "reset":
        print("✓ No cooldowns to clear (the fallback engine is not wired yet).")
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
        print(f"✗ unknown target {action!r}; use base, think, code, keys, or reset.",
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
    if not model:
        # Let OpenCode resolve its default model; only the provider is pinned.
        print("  note: no model given; opencode.json left unchanged.")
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
