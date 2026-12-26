"""The iOS backup reader for M-PESA SMS (the history route).

Text Message Forwarding cannot backfill, so the backlog only exists inside a
Finder backup. These tests build a small encrypted backup in a temp folder —
keybag, wrapped keys, AES-CBC files and all — and check the reader recovers the
M-PESA rows and stores them exactly like the live route. No real backup or
device is touched.
"""
from __future__ import annotations

import hashlib
import plistlib
import sqlite3
import struct
from datetime import datetime
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.keywrap import aes_key_wrap

from freeda_app.integrations import mpesa_balances
from freeda_app.integrations import mpesa_ios_backup
from freeda_app.integrations import mpesa_store

SENT = ("QGH7ABCD12 Confirmed. Kshs500.00 sent to JOHN DOE 0712345678 "
        "on 25/11/26 at 11:30 AM. New M-PESA balance is Kshs1,234.00.")
RECEIVED = ("QGH7ABCD13 Confirmed. You have received Kshs1,000.00 from JANE DOE "
            "0722000111 on 25/11/26 at 12:00 PM. New M-PESA balance is Kshs2,234.00.")


# --- fixture: build a real (small) encrypted backup -------------------------
def _make_sms_db(path: Path, rows) -> None:
    """rows: (rowid, sender, text, is_from_me, date_ticks)."""
    con = sqlite3.connect(path)
    con.executescript(
        "CREATE TABLE handle (ROWID INTEGER PRIMARY KEY, id TEXT);"
        "CREATE TABLE message (ROWID INTEGER PRIMARY KEY, text TEXT, "
        "attributedBody BLOB, is_from_me INTEGER, date INTEGER, "
        "handle_id INTEGER, service TEXT);"
    )
    handles: dict[str, int] = {}
    for rowid, sender, text, is_from_me, date in rows:
        if sender not in handles:
            handles[sender] = len(handles) + 1
            con.execute("INSERT INTO handle (ROWID, id) VALUES (?, ?)",
                        (handles[sender], sender))
        con.execute("INSERT INTO message (ROWID, text, is_from_me, date, handle_id, service) "
                    "VALUES (?, ?, ?, ?, ?, 'SMS')",
                    (rowid, text, is_from_me, date, handles[sender]))
    con.commit()
    con.close()


def _encrypt(data: bytes, key: bytes) -> bytes:
    pad = 16 - (len(data) % 16)
    data = data + bytes([pad]) * pad
    enc = Cipher(algorithms.AES(key), modes.CBC(b"\x00" * 16)).encryptor()
    return enc.update(data) + enc.finalize()


def _keybag(class_keys: dict[int, bytes], password: bytes,
            dpic: int = 1000, iters: int = 100) -> bytes:
    salt, dpsl = b"S" * 20, b"D" * 20
    round1 = hashlib.pbkdf2_hmac("sha256", password, dpsl, dpic, 32)
    passkey = hashlib.pbkdf2_hmac("sha1", round1, salt, iters, 32)

    def tlv(tag: bytes, body: bytes) -> bytes:
        return tag + struct.pack(">L", len(body)) + body

    out = tlv(b"VERS", struct.pack(">L", 4)) + tlv(b"TYPE", struct.pack(">L", 1))
    out += tlv(b"UUID", b"\x01" * 16) + tlv(b"WRAP", struct.pack(">L", 1))
    out += tlv(b"DPSL", dpsl) + tlv(b"DPIC", struct.pack(">L", dpic))
    out += tlv(b"SALT", salt) + tlv(b"ITER", struct.pack(">L", iters))
    for clas, ckey in class_keys.items():
        out += tlv(b"UUID", bytes([clas]) * 16)
        out += tlv(b"CLAS", struct.pack(">L", clas))
        out += tlv(b"WRAP", struct.pack(">L", 3))          # 1 | 2 => passphrase-protected
        out += tlv(b"KTYP", struct.pack(">L", 0))
        out += tlv(b"WPKY", aes_key_wrap(passkey, ckey))
    return out


def _file_blob(protection_class: int, wrapped_key: bytes | None, size: int) -> bytes:
    root: dict = {"ProtectionClass": protection_class, "Size": size, "LastModified": 0}
    objects: list = ["$null"]
    if wrapped_key is not None:
        root["EncryptionKey"] = plistlib.UID(1)
        objects.append({"NS.data": struct.pack(">I", len(wrapped_key)) + wrapped_key})
    objects.append(root)
    return plistlib.dumps({
        "$version": 100000, "$objects": objects,
        "$top": {"root": plistlib.UID(len(objects) - 1)},
        "$archiver": "NSKeyedArchiver",
    }, fmt=plistlib.FMT_BINARY)


def _write_manifest_db(path: Path, file_blob: bytes, file_id: str) -> None:
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE Files (fileID TEXT, domain TEXT, relativePath TEXT, "
                "flags INTEGER, file BLOB)")
    con.execute("INSERT INTO Files VALUES (?, ?, ?, ?, ?)",
                (file_id, "HomeDomain", "Library/SMS/sms.db", 1, file_blob))
    con.commit()
    con.close()


def _build_encrypted(directory: Path, password: bytes, rows, when=None) -> Path:
    directory.mkdir(parents=True)
    class4, manifest_key, file_key = bytes([4]) * 32, bytes([5]) * 32, bytes([6]) * 32
    file_id = hashlib.sha1(b"HomeDomain-Library/SMS/sms.db").hexdigest()

    plain = directory / "src.db"
    _make_sms_db(plain, rows)
    sms_bytes = plain.read_bytes()
    plain.unlink()
    (directory / file_id[:2]).mkdir()
    (directory / file_id[:2] / file_id).write_bytes(_encrypt(sms_bytes, file_key))

    manifest_plain = directory / "manifest-src.db"
    _write_manifest_db(manifest_plain, _file_blob(4, aes_key_wrap(class4, file_key),
                                                  len(sms_bytes)), file_id)
    manifest_bytes = manifest_plain.read_bytes()
    manifest_plain.unlink()
    (directory / "Manifest.db").write_bytes(_encrypt(manifest_bytes, manifest_key))

    (directory / "Manifest.plist").write_bytes(plistlib.dumps({
        "IsEncrypted": True,
        "Date": when or datetime(2026, 1, 1, 12, 0, 0),
        "BackupKeyBag": _keybag({4: class4}, password),
        "ManifestKey": struct.pack("<l", 4) + aes_key_wrap(class4, manifest_key),
    }, fmt=plistlib.FMT_BINARY))
    (directory / "Info.plist").write_bytes(plistlib.dumps({
        "Product Name": "iPhone", "Product Version": "18.0",
        "Target Identifier": directory.name,
    }, fmt=plistlib.FMT_BINARY))
    return directory


def _build_plain(directory: Path, rows, when=None) -> Path:
    directory.mkdir(parents=True)
    file_id = hashlib.sha1(b"HomeDomain-Library/SMS/sms.db").hexdigest()
    plain = directory / "src.db"
    _make_sms_db(plain, rows)
    (directory / file_id[:2]).mkdir()
    (directory / file_id[:2] / file_id).write_bytes(plain.read_bytes())
    plain.unlink()
    _write_manifest_db(directory / "Manifest.db", _file_blob(4, None, 0), file_id)
    (directory / "Manifest.plist").write_bytes(plistlib.dumps({
        "IsEncrypted": False, "Date": when or datetime(2026, 1, 1, 12, 0, 0)}))
    (directory / "Info.plist").write_bytes(plistlib.dumps({"Target Identifier": directory.name}))
    return directory


_ROWS = [
    (1, "MPESA", SENT, 0, 800_000_001),
    (2, "MPESA", RECEIVED, 0, 800_000_002),
    (3, "+254700111222", "Happy birthday!", 0, 800_000_003),
    (4, "MPESA", "QGH7ABCD12 a draft I sent", 1, 800_000_004),
]


@pytest.fixture
def wired(tmp_path, monkeypatch):
    monkeypatch.setenv(mpesa_ios_backup.ENV_FLAG, "1")
    monkeypatch.setenv(mpesa_ios_backup.ENV_CURSOR, str(tmp_path / "cursor.json"))
    monkeypatch.setattr(mpesa_store, "DB_PATH", tmp_path / "mpesa.sqlite3")
    monkeypatch.setattr(mpesa_balances, "DB_PATH", tmp_path / "mpesa.sqlite3")
    return tmp_path


# --- tests ------------------------------------------------------------------
def test_encrypted_backup_imports_transactions_and_balances(wired):
    backup = _build_encrypted(wired / "AAAA", b"hunter2", _ROWS)
    out = mpesa_ios_backup.sync(backup=backup, password=b"hunter2")
    assert out["ok"] is True
    assert out["encrypted"] is True
    assert out["scanned"] == 4
    assert out["accepted"] == 2          # SENT and RECEIVED; the draft and the greeting are not M-PESA
    assert out["balances"] == 2
    assert mpesa_store.stats()["count"] == 2
    assert mpesa_balances.stats()["count"] == 2


def test_second_run_reads_nothing_new(wired):
    backup = _build_encrypted(wired / "AAAA", b"hunter2", _ROWS)
    assert mpesa_ios_backup.sync(backup=backup, password=b"hunter2")["accepted"] == 2
    again = mpesa_ios_backup.sync(backup=backup, password=b"hunter2")
    assert again["scanned"] == 0 and again["accepted"] == 0
    assert mpesa_store.stats()["count"] == 2


def test_wrong_password_is_refused_without_writing(wired):
    backup = _build_encrypted(wired / "AAAA", b"hunter2", _ROWS)
    out = mpesa_ios_backup.sync(backup=backup, password=b"wrong")
    assert out["ok"] is False
    assert "passphrase" in out["reason"]
    assert mpesa_store.stats()["count"] == 0


def test_encrypted_backup_needs_a_password(wired, monkeypatch):
    monkeypatch.delenv(mpesa_ios_backup.ENV_PASSWORD, raising=False)
    backup = _build_encrypted(wired / "AAAA", b"hunter2", _ROWS)
    out = mpesa_ios_backup.sync(backup=backup, password=None)
    assert out["ok"] is False and "passphrase" in out["reason"]


def test_password_comes_from_the_environment(wired, monkeypatch):
    monkeypatch.setenv(mpesa_ios_backup.ENV_PASSWORD, "hunter2")
    backup = _build_encrypted(wired / "AAAA", b"hunter2", _ROWS)
    assert mpesa_ios_backup.sync(backup=backup)["accepted"] == 2


def test_unencrypted_backup_is_read_plainly(wired):
    backup = _build_plain(wired / "AAAA", _ROWS)
    out = mpesa_ios_backup.sync(backup=backup, password=None)
    assert out["ok"] is True and out["encrypted"] is False
    assert out["accepted"] == 2


def test_flag_off_does_nothing(wired, monkeypatch):
    monkeypatch.delenv(mpesa_ios_backup.ENV_FLAG, raising=False)
    backup = _build_encrypted(wired / "AAAA", b"hunter2", _ROWS)
    out = mpesa_ios_backup.sync(backup=backup, password=b"hunter2")
    assert out["ok"] is False and "off" in out["reason"]
    assert mpesa_store.stats()["count"] == 0


def test_auto_discovers_the_newest_backup(wired, monkeypatch):
    monkeypatch.setenv(mpesa_ios_backup.ENV_BACKUP, str(wired / "root"))
    _build_encrypted(wired / "root" / "OLD", b"hunter2", _ROWS[:1], when=datetime(2026, 1, 1))
    _build_encrypted(wired / "root" / "NEW", b"hunter2", _ROWS, when=datetime(2026, 6, 1))
    out = mpesa_ios_backup.sync(password=b"hunter2")
    assert out["ok"] is True and out["backup"] == "NEW"
    assert out["accepted"] == 2


def test_switching_backup_resets_the_cursor(wired):
    old = _build_encrypted(wired / "OLD", b"hunter2", _ROWS)
    assert mpesa_ios_backup.sync(backup=old, password=b"hunter2")["accepted"] == 2
    new = _build_encrypted(wired / "NEW", b"hunter2", [(1, "MPESA", RECEIVED, 0, 800_000_009)])
    assert mpesa_ios_backup.sync(backup=new, password=b"hunter2")["scanned"] == 1


def test_list_backups_reports_encryption(wired, monkeypatch):
    monkeypatch.setenv(mpesa_ios_backup.ENV_BACKUP, str(wired / "root"))
    _build_encrypted(wired / "root" / "AAAA", b"hunter2", _ROWS)
    _build_plain(wired / "root" / "BBBB", _ROWS)
    listed = {item["path"].name: item["encrypted"] for item in mpesa_ios_backup.list_backups()}
    assert listed == {"AAAA": True, "BBBB": False}


def test_chunked_stream_round_trips_across_the_1MiB_boundary(wired):
    # A payload larger than the 1 MiB read block: the CBC chain must carry across chunks.
    key = bytes([7]) * 32
    payload = (b"M-PESA balance report " * 60000)[: 1024 * 1024 + 100]
    src = wired / "big.enc"
    src.write_bytes(_encrypt(payload, key))
    dest = wired / "big.plain"
    size = mpesa_ios_backup._decrypt_stream(src, dest, key)
    assert size == len(payload)
    assert dest.read_bytes() == payload
    assert oct(dest.stat().st_mode & 0o777) == "0o600"


def test_not_a_backup_is_a_clean_error(wired):
    out = mpesa_ios_backup.sync(backup=wired / "nope", password=b"x")
    assert out["ok"] is False and out["scanned"] == 0


def test_cli_list_and_disabled_exit_codes(wired, monkeypatch, capsys):
    monkeypatch.setenv(mpesa_ios_backup.ENV_BACKUP, str(wired / "root"))
    _build_plain(wired / "root" / "BBBB", _ROWS)
    assert mpesa_ios_backup.main(["--list"]) == 0
    assert "BBBB" in capsys.readouterr().out
    monkeypatch.delenv(mpesa_ios_backup.ENV_FLAG, raising=False)
    assert mpesa_ios_backup.main([]) == 2
