"""`freeda code-brain <model>` — set the model OpenCode (Freeda's code mode) uses.

Delegates to the workspace-level ``opencode_model`` module so there is a single
source of truth for writing ``~/.config/opencode/opencode.json`` and keeping
``FREEDA_OPENCODE_MODEL`` in sync.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

# Make the workspace root (parent of freeda-cli/) importable so we can reuse
# opencode_model.py instead of duplicating its logic.
_WORKSPACE = Path(__file__).resolve().parent.parent


def _candidate_roots() -> list[Path]:
    roots: list[Path] = []
    # Installed package dir (where a bundled copy lives).
    roots.append(Path(__file__).resolve().parent)
    # Workspace root (dev/editable layout).
    roots.append(_WORKSPACE)
    # Current working directory.
    roots.append(Path.cwd())
    # Explicit overrides.
    for env in ("FREEDA_WORKSPACE", "FREEDA_AGENT_PATH"):
        val = os.environ.get(env)
        if val:
            p = Path(val)
            roots.append(p if p.is_dir() else p.parent)
    # Common default location.
    roots.append(Path.home() / "Documents" / "Agentic Work" / "freeda-ai")
    # De-dup while preserving order.
    seen: set[str] = set()
    out: list[Path] = []
    for r in roots:
        key = str(r)
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out


def _load_opencode_model():
    # 1. Already importable as a top-level module (installed copy).
    try:
        from freeda_app.runtime import opencode_model  # type: ignore

        return opencode_model
    except Exception:
        pass
    # 2. Load from a candidate file location.
    import importlib.util

    for root in _candidate_roots():
        candidate = root / "opencode_model.py"
        if not candidate.is_file():
            packaged = root / "app" / "freeda_app" / "runtime" / "opencode_model.py"
            if packaged.is_file():
                candidate = packaged
        if candidate.is_file():
            spec = importlib.util.spec_from_file_location("opencode_model", candidate)
            if spec and spec.loader:
                module = importlib.util.module_from_spec(spec)
                sys.modules["opencode_model"] = module
                try:
                    spec.loader.exec_module(module)
                    return module
                except Exception as exc:
                    print(f"✗ Failed to load {candidate}: {exc}", file=sys.stderr)
                    sys.modules.pop("opencode_model", None)
    print("✗ Could not locate opencode_model.py in any of:", file=sys.stderr)
    for root in _candidate_roots():
        print(f"    {root / 'opencode_model.py'}", file=sys.stderr)
    return None


def cmd_code_brain(args: argparse.Namespace) -> int:
    """Set the model OpenCode will use."""
    model = (args.model or "").strip()
    if not model:
        print("✗ A model id is required, e.g. "
              "`freeda code-brain anthropic/claude-sonnet-4-5`", file=sys.stderr)
        return 2

    om = _load_opencode_model()
    if om is None:
        return 1

    print("⚡ Freeda code-brain")
    print("─" * 40)
    print(f"  model: {model}")

    env_file = getattr(args, "env_file", None)
    if env_file is None:
        # Prefer an existing project .env from the candidate roots.
        for root in _candidate_roots():
            candidate = root / ".env"
            if candidate.is_file():
                env_file = candidate
                break
        else:
            env_file = _WORKSPACE / ".env"

    try:
        result = om.set_opencode_model(
            model,
            update_env=True,
            persist_env=not getattr(args, "no_persist_env", False),
            update_pyclaw=getattr(args, "update_pyclaw", False),
            env_file=env_file,
        )
    except ValueError as exc:
        print(f"✗ {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # pragma: no cover - defensive
        print(f"✗ Failed to set OpenCode model: {exc}", file=sys.stderr)
        return 1

    print(f"  ✓ opencode.json updated: {result.get('opencode_config')}")
    print("  ✓ FREEDA_OPENCODE_MODEL set for this process")
    wrote = result.get("env_file")
    if wrote and not str(wrote).startswith("failed"):
        print(f"  ✓ FREEDA_OPENCODE_MODEL saved to .env: {wrote}")
    elif wrote:
        print(f"  ! could not update .env: {wrote}", file=sys.stderr)
    if result.get("pyclaw_config"):
        print(f"  ✓ pyclaw: {result.get('pyclaw_config')}")
    print()
    if wrote and not str(wrote).startswith("failed"):
        print("Restart Freeda to apply it: `freeda refresh` (or `freeda wake`).")
    else:
        print("FREEDA_OPENCODE_MODEL was NOT saved to .env; add it manually if you")
        print("want it to stick.")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="freeda code-brain")
    parser.add_argument("model", help="Model id, e.g. anthropic/claude-sonnet-4-5")
    parser.add_argument("--update-pyclaw", action="store_true",
                        help="Also update ~/.pyclaw/pyclaw.json when opencode is active.")
    parser.add_argument("--no-persist-env", action="store_true",
                        help="Do not write FREEDA_OPENCODE_MODEL to the .env file.")
    parser.add_argument("--env-file", default=None, help="Path to the .env file to edit.")
    ns = parser.parse_args()
    raise SystemExit(cmd_code_brain(ns))
