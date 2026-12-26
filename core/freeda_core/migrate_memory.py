"""One-shot migration from the legacy markdown files to the Phase 2 layout.

Reads the pre-Phase-2 files and writes the four-file layout:

  * ``~/.pyclaw/freeda_identity.md``  ->  master.md + relationships.md + identity.md
  * ``~/.pyclaw/freeda_contacts.md``  ->  contacts.md

Safety:

  * ``--dry-run`` (default) prints what would change and writes nothing.
  * A real run backs up every legacy file to ``<home>/backups/<timestamp>/``
    first, so the change is reversible.
  * Existing transcripts and the legacy files themselves are never edited in
    place unless ``--stub-legacy`` is passed, which leaves a read-only pointer
    at the old paths for one release.

Run it with ``python -m freeda_core.migrate_memory [--commit] [--stub-legacy]``.
"""
from __future__ import annotations

import argparse
import difflib
import shutil
import sys
import time
from collections import OrderedDict
from pathlib import Path
from typing import Optional

from . import memory_files, paths

# Sections of the legacy identity file that hold owner profile material.
_KEEP_SECTIONS = ("Identity", "Contact", "Preferences", "Work", "Education",
                  "Interests", "Character", "Skills", "Working context")

_STUB = (
    "<!-- migrated by Phase 2 of the Freeda implementation plan -->\n"
    "This file has moved. See {target}.\n"
)


def _sections(text: str) -> "OrderedDict[str, list[str]]":
    """Split a markdown file into ``{heading: [lines]}`` (headings excluded)."""
    out: "OrderedDict[str, list[str]]" = OrderedDict()
    current: Optional[str] = None
    for raw in (text or "").splitlines():
        line = raw.rstrip()
        if line.startswith("# "):
            current = line[2:].strip()
            out.setdefault(current, [])
            continue
        if current is not None:
            out[current].append(line)
    return out


def _is_user_line(line: str) -> bool:
    return line.lstrip().startswith("- User is ")


def _relationship_entries(sections: "OrderedDict[str, list[str]]") -> dict[str, str]:
    """Edges: person -> owner/Freeda, from the Relationships section and the
    ``- User is …`` lines that carry a person's details in the wrong file."""
    edges: dict[str, str] = {}
    for line in sections.get("Relationships", []):
        stripped = line.strip()
        if not stripped.startswith("- ") or ":" not in stripped:
            continue
        key, value = stripped[2:].split(":", 1)
        edges[key.strip()] = value.strip()
    for lines in sections.values():
        for line in lines:
            if not _is_user_line(line):
                continue
            body = line.strip()[2:].strip()
            tail = body[len("User is "):]
            person = tail.split(",", 1)[0].strip()
            rest = tail.split(",", 1)[1].strip() if "," in tail else tail
            if person:
                edges[person] = rest
    return edges


def _master_entries(sections: "OrderedDict[str, list[str]]") -> dict[str, str]:
    entries: dict[str, str] = {}
    for name in _KEEP_SECTIONS:
        lines = [ln for ln in sections.get(name, []) if not _is_user_line(ln)]
        body = "\n".join(lines).strip("\n")
        if body.strip():
            entries[name] = body
    return entries


def plan(*, home: Optional[Path] = None) -> dict[Path, str]:
    """Compute the target file contents without writing anything."""
    root = Path(home) if home is not None else paths.home()
    identity_text = memory_files._read(memory_files.legacy_identity_path())
    contacts_text = memory_files._read(memory_files.legacy_contacts_path())
    sections = _sections(identity_text)

    master = memory_files._render_entries_for(_master_entries(sections))
    relationships = memory_files._render_entries_for(_relationship_entries(sections))

    outputs: dict[Path, str] = {}
    if master.strip():
        outputs[root / "principals" / "owner" / "master.md"] = master
    if relationships.strip():
        outputs[root / "principals" / "owner" / "relationships.md"] = relationships
    if contacts_text.strip():
        outputs[root / "principals" / "owner" / "contacts.md"] = contacts_text
    seed = memory_files.Entry(
        title="Freeda's self",
        body=("Facts, personality and principles Freeda has about herself. "
              "Edited only through self_set and owner approval."),
        id=memory_files.stable_id("Freeda's self"), scope="owner")
    outputs[root / "global" / "identity.md"] = memory_files.render_entries([seed])
    return outputs


def _diff(before: str, after: str) -> list[str]:
    return list(difflib.unified_diff(
        before.splitlines(), after.splitlines(),
        fromfile="existing", tofile="migrated", lineterm=""))


def run(*, dry_run: bool = True, stub_legacy: bool = False,
        home: Optional[Path] = None) -> dict:
    """Plan (and optionally commit) the migration. Returns a report."""
    root = Path(home) if home is not None else paths.home()
    outputs = plan(home=root)
    legacy = [memory_files.legacy_identity_path(),
              memory_files.legacy_contacts_path()]
    present = [p for p in legacy if p.exists()]

    report: dict = {"dry_run": dry_run, "backup": None,
                    "written": [], "unchanged": [], "diff": [],
                    "legacy": [str(p) for p in present]}

    for target, text in outputs.items():
        if target.exists() and memory_files._read(target) == text:
            report["unchanged"].append(str(target))
        else:
            report["written"].append(str(target))
            report["diff"].extend(_diff(memory_files._read(target), text))

    if dry_run:
        return report

    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = root / "backups" / stamp
    paths.ensure_private_dir(backup)
    for path in present:
        shutil.copy2(path, backup / path.name)
    report["backup"] = str(backup)

    for target, text in outputs.items():
        paths.write_private(target, text)

    if stub_legacy:
        stub_targets = {
            memory_files.legacy_identity_path(): memory_files.master_path(),
            memory_files.legacy_contacts_path(): memory_files.contacts_path(),
        }
        fallback = next(iter(outputs)) if outputs else root
        for path in present:
            paths.write_private(path, _STUB.format(
                target=stub_targets.get(path, fallback)))
    return report


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit", action="store_true",
                        help="write the migration (default is a dry run)")
    parser.add_argument("--stub-legacy", action="store_true",
                        help="leave a read-only pointer at the old paths")
    args = parser.parse_args(argv)

    report = run(dry_run=not args.commit, stub_legacy=args.stub_legacy)
    mode = "DRY RUN" if report["dry_run"] else "COMMITTED"
    print(f"[migrate_memory] {mode}")
    print(f"  legacy files: {', '.join(report['legacy']) or '(none)'}")
    print(f"  would write:  {len(report['written'])}  "
          f"unchanged: {len(report['unchanged'])}")
    for path in report["written"]:
        print(f"    + {path}")
    if report["backup"]:
        print(f"  backup: {report['backup']}")
    if report["diff"]:
        print("\n".join(report["diff"][:200]))
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry
    sys.exit(main())
