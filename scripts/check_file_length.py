#!/usr/bin/env python3
"""The 700-line file rule, enforced as a ratchet.

Rule (AGENTS.md): no Python file may exceed 700 lines. The 39 files that
predate the rule are pinned in ``file_length_baseline.json`` at their size on
2026-12-20 and may only shrink; everything else is held to 700.

Usage:
    check_file_length.py           report violations, exit 1 when any exist
    check_file_length.py --shrink  lower pins for files that shrank, drop pins
                                   for files now at or under 700, exit 0
"""
from __future__ import annotations

import sys
from pathlib import Path

MAX_LINES = 700
ROOT = Path(__file__).resolve().parents[1]
BASELINE = Path(__file__).with_name("file_length_baseline.json")
SCAN_DIRS = ("freeda_app", "freeda_core", "freeda-cli", "scripts", "tests", "prototypes")


def _pins() -> dict[str, int]:
    import json

    return {k: int(v) for k, v in json.loads(BASELINE.read_text())["pins"].items()}


def _py_files() -> list[Path]:
    out: list[Path] = []
    for d in SCAN_DIRS:
        base = ROOT / d
        if base.is_dir():
            out.extend(p for p in base.rglob("*.py") if "__pycache__" not in p.parts)
    return sorted(out)


def _lengths() -> dict[str, int]:
    return {
        str(p.relative_to(ROOT)): sum(1 for _ in p.open(encoding="utf-8", errors="replace"))
        for p in _py_files()
    }


def main(argv: list[str]) -> int:
    lengths = _lengths()
    pins = _pins()

    if "--shrink" in argv:
        changed = []
        for path, pin in sorted(pins.items()):
            now = lengths.get(path)
            if now is None:
                continue  # file gone — the pin is harmless history; prune manually
            if now <= MAX_LINES:
                del pins[path]
                changed.append(f"  {path}: {pin} -> GRADUATED (now {now}, under {MAX_LINES})")
            elif now < pin:
                pins[path] = now
                changed.append(f"  {path}: {pin} -> {now}")
        if changed:
            import json

            doc = json.loads(BASELINE.read_text())
            doc["pins"] = {path: pins[path] for path in sorted(pins)}
            BASELINE.write_text(json.dumps(doc, indent=1) + "\n")
            print("pins lowered:")
            print("\n".join(changed))
        else:
            print("nothing shrank since the baseline was written")
        return 0

    violations = []
    for path, n in sorted(lengths.items()):
        pin = pins.get(path)
        if pin is not None:
            if n > pin:
                violations.append(f"  {path}: {n} lines — pinned at {pin}, a grandfathered file may only shrink")
        elif n > MAX_LINES:
            violations.append(f"  {path}: {n} lines — over the {MAX_LINES}-line rule")
    if violations:
        print(f"file-length violations ({len(violations)}):")
        print("\n".join(violations))
        print("\nSplit the file, or for a grandfathered file shrink it below its pin first.")
        return 1
    print(f"file length ok: {len(lengths)} files, {len(pins)} grandfathered pins, nothing over budget")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
