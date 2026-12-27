from __future__ import annotations

from pathlib import Path

import pytest

from freeda_core import memory_files, migrate_memory

LEGACY_IDENTITY = """\
# Identity
- Name: Fred Omollo
- Preferred: Fred
- Timezone: Africa/Nairobi

# Contact
- Title: Founder
- Mobile: +254700000000

# Relationships
- Partner: Tasha

# Preferences
- Reply style: short
- User is Bryan Omollo, Fred's elder brother. Contact: bryan@example.com
"""

LEGACY_CONTACTS = """\
## Fred Omollo
- Relationship: Self
- Primary email: fred@example.com

## Marion Natasha Njuguna
- Relationship: girlfriend
- Names: Tasha (preferred)
- Pet name: Cookie
"""


@pytest.fixture
def legacy(tmp_path, monkeypatch):
    home = tmp_path / "legacy"
    home.mkdir(parents=True)
    (home / "freeda_identity.md").write_text(LEGACY_IDENTITY)
    (home / "freeda_contacts.md").write_text(LEGACY_CONTACTS)
    monkeypatch.setenv("FREEDA_LEGACY_HOME", str(home))
    return home


def test_dry_run_writes_nothing(freeda_home, legacy):
    report = migrate_memory.run(dry_run=True)
    assert report["written"]
    assert report["backup"] is None
    assert not memory_files.master_path().exists()
    assert not memory_files.contacts_path().exists()
    assert not memory_files.relationships_path().exists()
    assert not (freeda_home / "global" / "identity.md").exists()


def test_commit_creates_files_and_backup(freeda_home, legacy):
    report = migrate_memory.run(dry_run=False)
    assert memory_files.master_path().exists()
    assert memory_files.contacts_path().exists()
    assert memory_files.relationships_path().exists()
    assert (freeda_home / "global" / "identity.md").exists()
    assert Path(report["backup"]).is_dir()
    # Backup holds the originals, so the change is reversible.
    assert (Path(report["backup"]) / "freeda_identity.md").read_text() == LEGACY_IDENTITY


def test_contacts_are_byte_identical(freeda_home, legacy):
    migrate_memory.run(dry_run=False)
    assert memory_files.contacts_path().read_text() == LEGACY_CONTACTS


def test_master_carries_name_and_relationships_carry_edges(freeda_home, legacy):
    migrate_memory.run(dry_run=False)
    master = memory_files.master_path().read_text()
    assert "- Name: Fred Omollo" in master
    assert "- Title: Founder" in master
    relationships = memory_files.relationships_path().read_text()
    assert "Partner" in relationships
    assert "Bryan Omollo" in relationships


def test_email_output_identical_before_and_after(freeda_home, legacy):
    from freeda_app.integrations import email_recipients
    from freeda_app.integrations import email_signature

    before_name = email_signature.owner_name()
    before_signature = email_signature.fred_signature_text()
    before_recipient = email_recipients.resolve("Tasha")

    migrate_memory.run(dry_run=False)

    assert email_signature.owner_name() == before_name == "Fred Omollo"
    assert email_signature.fred_signature_text() == before_signature
    assert email_recipients.resolve("Tasha") == before_recipient


def test_rerun_is_idempotent(freeda_home, legacy):
    migrate_memory.run(dry_run=False)
    master = memory_files.master_path().read_text()
    report = migrate_memory.run(dry_run=False)
    assert memory_files.master_path().read_text() == master
    assert str(memory_files.master_path()) in report["unchanged"]
