"""Read M-PESA SMS from a local iPhone backup (the history route).

Text Message Forwarding only copies SMS that arrive *after* it is switched on, so
the live reader (:mod:`mpesa_messages`) cannot see the backlog. A Finder backup
of the phone holds the full ``Library/SMS/sms.db``. This module pulls that one
database out of a backup — decrypting it when the backup is encrypted — and feeds
its rows through the *same* parsers as the live route, into the same local store
(:mod:`mpesa_store`, :mod:`mpesa_balances`).

Nothing leaves the machine. The backup is read-only; the decrypted copy is a
private temporary file removed when the run ends; the passphrase is used in
memory only and is never logged or stored.

The backup format and keybag layout follow the public iOS backup spec (the same
one implemented by ``iphone_backup_decrypt``/``iphone-dataprotection`` and
documented at https://stackoverflow.com/a/13793043): files are AES-256-CBC
encrypted with a zero IV as one continuous stream, each file key is wrapped
(RFC 3394) with its protection-class key, and the class keys are wrapped with a
key derived from the passphrase by PBKDF2-SHA256 (``DPSL``/``DPIC``) then
PBKDF2-SHA1 (``SALT``/``ITER``). See decision 0057.
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import plistlib
import shutil
import sqlite3
import struct
import sys
import tempfile
from pathlib import Path
from typing import Any, Iterator

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.keywrap import InvalidUnwrap, aes_key_unwrap

from freeda_app.integrations import mpesa_messages
from freeda_core import paths

ENV_FLAG = "FREEDA_MPESA_IOS_BACKUP"
ENV_BACKUP = "FREEDA_IOS_BACKUP_DIR"
ENV_PASSWORD = "FREEDA_IOS_BACKUP_PASSWORD"
ENV_CURSOR = "FREEDA_MPESA_IOS_BACKUP_CURSOR"
DEFAULT_ROOT = Path.home() / "Library" / "Application Support" / "MobileSync" / "Backup"

# Where the SMS database lives inside the backup, and the domain it sits under.
SMS_RELATIVE_PATH = "Library/SMS/sms.db"
SMS_DOMAIN = "HomeDomain"

_BLOCK = 16
_CHUNK = 1024 * 1024          # read the cipher stream a megabyte at a time
_MAX_DPIC = 20_000_000        # guard against a malicious Manifest.plist (DoS)
_MAX_ITER = 1_000_000
_WRAP_PASSPHRASE = 2
_TRUE = frozenset({"1", "true", "yes", "on"})


class BackupError(Exception):
    """A backup could not be read (missing, unreadable, or malformed)."""


class NotEncryptedError(BackupError):
    """An encrypted-backup operation was attempted on a plain backup."""


class BadPasswordError(BackupError):
    """The backup passphrase did not unlock the keybag."""


def enabled() -> bool:
    """True when the iOS backup importer is turned on (``FREEDA_MPESA_IOS_BACKUP``)."""
    return str(os.environ.get(ENV_FLAG) or "").strip().lower() in _TRUE


def backups_root() -> Path:
    raw = os.environ.get(ENV_BACKUP) or str(DEFAULT_ROOT)
    return Path(os.path.expanduser(raw))


def cursor_path() -> Path:
    override = os.environ.get(ENV_CURSOR)
    if override:
        return Path(os.path.expanduser(override))
    return paths.home() / "mpesa_ios_backup.json"


# ---------------------------------------------------------------------------
# Crypto: keybag, key unwrap, and the continuous-CBC file stream
# ---------------------------------------------------------------------------
def _tlv_blocks(blob: bytes) -> Iterator[tuple[bytes, bytes]]:
    """Yield ``(tag, body)`` pairs from a keybag's tag/length/value stream."""
    pos = 0
    while pos + 8 <= len(blob):
        tag = blob[pos:pos + 4]
        length = struct.unpack(">L", blob[pos + 4:pos + 8])[0]
        yield tag, blob[pos + 8:pos + 8 + length]
        pos += 8 + length


def _pbkdf2(hash_name: str, password: bytes, salt: bytes, iterations: int) -> bytes:
    return hashlib.pbkdf2_hmac(hash_name, password, salt, iterations, 32)


def _validate_iterations(value: Any, name: str, maximum: int) -> int:
    if not isinstance(value, int) or value < 1 or value > maximum:
        raise BackupError(f"invalid keybag {name} iteration count")
    return value


class _Keybag:
    """The backup keybag: unlock it with the passphrase, then unwrap file keys."""

    def __init__(self, blob: bytes) -> None:
        self.attrs: dict[bytes, Any] = {}
        self.classes_data: dict[int, dict[bytes, Any]] = {}
        self.classes_keys: dict[int, bytes] = {}
        self.passphrase_key: bytes | None = None
        self._parse(blob)

    def _parse(self, blob: bytes) -> None:
        current: dict[bytes, Any] | None = None
        global_uuid_seen = False
        for tag, body in _tlv_blocks(blob):
            value: Any = struct.unpack(">L", body)[0] if len(body) == 4 else body
            if tag == b"UUID" and not global_uuid_seen:
                global_uuid_seen = True
                continue                      # the leading global UUID
            if tag == b"WRAP" and current is None:
                continue                      # the leading global WRAP
            if tag == b"UUID":
                if current is not None and b"CLAS" in current:
                    self.classes_data[int(current[b"CLAS"])] = current
                current = {b"UUID": body}
            elif tag in (b"CLAS", b"WRAP", b"WPKY", b"KTYP", b"PBKY"):
                if current is None:
                    raise BackupError("malformed keybag")
                current[tag] = value
            else:
                self.attrs[tag] = value
        if current is not None and b"CLAS" in current:
            self.classes_data[int(current[b"CLAS"])] = current

    def unlock(self, passphrase: bytes) -> None:
        """Derive the passphrase key and unwrap every class key it protects."""
        dpic = _validate_iterations(self.attrs.get(b"DPIC"), "DPIC", _MAX_DPIC)
        iters = _validate_iterations(self.attrs.get(b"ITER"), "ITER", _MAX_ITER)
        round1 = _pbkdf2("sha256", passphrase, self.attrs[b"DPSL"], dpic)
        self.passphrase_key = _pbkdf2("sha1", round1, self.attrs[b"SALT"], iters)
        unlocked = False
        for protection_class, data in self.classes_data.items():
            wrapped = data.get(b"WPKY")
            wrap = data.get(b"WRAP", 0)
            if not wrapped or not isinstance(wrap, int) or not (wrap & _WRAP_PASSPHRASE):
                continue
            try:
                self.classes_keys[protection_class] = aes_key_unwrap(self.passphrase_key, bytes(wrapped))
                unlocked = True
            except InvalidUnwrap:
                raise BadPasswordError("backup passphrase did not unlock the keybag") from None
        if not unlocked:
            raise BadPasswordError("backup passphrase did not unlock the keybag")

    def unwrap(self, protection_class: int, wrapped_file_key: bytes) -> bytes:
        """Unwrap a file key (RFC 3394) with the key for its protection class."""
        class_key = self.classes_keys.get(int(protection_class))
        if class_key is None:
            raise BackupError(f"no key for protection class {protection_class}")
        if len(wrapped_file_key) != 0x28:
            raise BackupError("invalid wrapped file key length")
        try:
            return aes_key_unwrap(class_key, wrapped_file_key)
        except InvalidUnwrap:
            raise BackupError("failed to unwrap a file key") from None


def _decrypt_stream(src: Path, dest: Path, key: bytes) -> int:
    """Decrypt one backup file to ``dest``; return the plaintext size.

    The whole file is one AES-CBC stream with a zero IV, read in chunks so a
    large ``sms.db`` is never held in memory. Only the final chunk carries
    CBC padding, which is validated and removed.
    """
    total = src.stat().st_size
    if total % _BLOCK:
        raise BackupError("encrypted file is not block aligned")
    decryptor = Cipher(algorithms.AES(key), modes.CBC(b"\x00" * _BLOCK)).decryptor()
    remaining = total
    written = 0
    with open(src, "rb") as fin:
        fd = os.open(dest, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "wb") as fout:
                while True:
                    chunk = fin.read(min(_CHUNK, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                    out = decryptor.update(chunk)
                    if remaining == 0:
                        out += decryptor.finalize()
                        pad = out[-1] if out else 0
                        if pad == 0 or pad > _BLOCK or pad > len(out) or out[-1:] * pad != out[-pad:]:
                            raise BackupError("invalid CBC padding")
                        out = out[:-pad]
                    fout.write(out)
                    written += len(out)
        except BaseException:
            try:
                dest.unlink()
            except OSError:
                pass
            raise
    return written


# ---------------------------------------------------------------------------
# The backup itself: plists, Manifest.db, and one file out of it
# ---------------------------------------------------------------------------
def _load_plist(path: Path) -> dict[str, Any]:
    try:
        with open(path, "rb") as handle:
            return plistlib.load(handle)
    except (OSError, plistlib.InvalidFileException) as exc:
        raise BackupError(f"cannot read {path.name}") from exc


def _backup_file(backup: Path, file_id: str) -> Path:
    if not file_id or any(ch not in "0123456789abcdefABCDEF" for ch in file_id):
        raise BackupError("invalid file id in Manifest.db")
    sub = backup / file_id[:2] / file_id
    return sub if sub.is_file() else backup / file_id


def _file_metadata(blob: bytes) -> dict[str, Any]:
    """Read protection class, wrapped key and size out of a ``Files.file`` plist."""
    try:
        plist = plistlib.loads(blob)
        objects = plist["$objects"]
        data = objects[plist["$top"]["root"].data]
        wrapped = None
        if "EncryptionKey" in data:
            wrapped = bytes(objects[data["EncryptionKey"].data]["NS.data"])[4:]
        return {
            "protection_class": int(data["ProtectionClass"]),
            "encryption_key": wrapped,
            "size": int(data.get("Size") or 0),
        }
    except (KeyError, TypeError, ValueError, IndexError, plistlib.InvalidFileException) as exc:
        raise BackupError("malformed file metadata in Manifest.db") from exc


def list_backups() -> list[dict[str, Any]]:
    """Every backup under the root, newest first, with device and encryption info."""
    root = backups_root()
    if not root.is_dir():
        return []
    found: list[dict[str, Any]] = []
    for entry in root.iterdir():
        if not entry.is_dir():
            continue
        manifest_plist = entry / "Manifest.plist"
        if not manifest_plist.is_file():
            continue
        try:
            manifest = _load_plist(manifest_plist)
        except BackupError:
            continue
        info: dict[str, Any] = {}
        if (entry / "Info.plist").is_file():
            try:
                info = _load_plist(entry / "Info.plist")
            except BackupError:
                info = {}
        last = manifest.get("Date") if manifest.get("Date") else info.get("Last Backup Date")
        found.append({
            "path": entry,
            "udid": str(info.get("Target Identifier") or entry.name),
            "encrypted": bool(manifest.get("IsEncrypted")),
            "product": str(info.get("Product Name") or ""),
            "version": str(info.get("Product Version") or ""),
            "last_backup": last.isoformat() if hasattr(last, "isoformat") else (str(last) if last else ""),
        })
    found.sort(key=lambda item: item["last_backup"], reverse=True)
    return found


def newest_backup() -> dict[str, Any] | None:
    candidates = list_backups()
    return candidates[0] if candidates else None


def _open_manifest(backup: Path, password: bytes | None) -> tuple[sqlite3.Connection, _Keybag | None, str]:
    """Open ``Manifest.db`` (decrypting it if needed); return its connection, keybag, temp dir."""
    manifest_db = backup / "Manifest.db"
    if not manifest_db.is_file():
        raise BackupError("backup has no Manifest.db")
    manifest = _load_plist(backup / "Manifest.plist")
    if not manifest.get("IsEncrypted"):
        connection = sqlite3.connect(f"file:{manifest_db}?mode=ro", uri=True)
        return connection, None, ""
    if not password:
        raise BadPasswordError("backup is encrypted; a passphrase is required")
    keybag = _Keybag(bytes(manifest["BackupKeyBag"]))
    keybag.unlock(password)
    manifest_key = bytes(manifest["ManifestKey"])
    protection_class = struct.unpack("<l", manifest_key[:4])[0]
    key = keybag.unwrap(protection_class, manifest_key[4:])
    temp_dir = tempfile.mkdtemp(prefix="freeda-ios-manifest-")
    decrypted = Path(temp_dir) / "Manifest.db"
    _decrypt_stream(manifest_db, decrypted, key)
    connection = sqlite3.connect(f"file:{decrypted}?mode=ro", uri=True)
    return connection, keybag, temp_dir


def _find_sms_row(conn: sqlite3.Connection) -> tuple[str, bytes] | None:
    query = ("SELECT fileID, file FROM Files "
             "WHERE relativePath = ? AND domain LIKE ? AND flags = 1 "
             "ORDER BY domain, relativePath LIMIT 1")
    for domain in (SMS_DOMAIN, "%"):
        row = conn.execute(query, (SMS_RELATIVE_PATH, domain)).fetchone()
        if row:
            return str(row[0]), bytes(row[1])
    return None


def extract_sms_db(backup: Path, dest: Path, password: bytes | None = None) -> dict[str, Any]:
    """Decrypt ``Library/SMS/sms.db`` from a backup into ``dest``.

    Returns counts only (never message content). ``dest`` is written ``0600``.
    """
    conn, keybag, temp_dir = _open_manifest(backup, password)
    try:
        found = _find_sms_row(conn)
        if found is None:
            raise BackupError("this backup does not contain Library/SMS/sms.db")
        file_id, blob = found
        meta = _file_metadata(blob)
        source = _backup_file(backup, file_id)
        if not source.is_file():
            raise BackupError("the SMS database is missing from the backup")
        if meta["encryption_key"] is None:
            shutil.copyfile(source, dest)          # an unencrypted backup copies files as-is
            os.chmod(dest, 0o600)
            size = dest.stat().st_size
        else:
            if keybag is None:
                raise BackupError("encrypted file in an unencrypted backup")
            file_key = keybag.unwrap(meta["protection_class"], meta["encryption_key"])
            size = _decrypt_stream(source, dest, file_key)
        return {"file_id": file_id, "encrypted": meta["encryption_key"] is not None, "size": size}
    finally:
        conn.close()
        if temp_dir:
            shutil.rmtree(temp_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# The import itself
# ---------------------------------------------------------------------------
def _read_cursor() -> dict[str, Any]:
    try:
        data = json.loads(cursor_path().read_text(encoding="utf-8"))
        return {"backup": str(data.get("backup") or ""), "rowid": int(data.get("rowid") or 0)}
    except (OSError, ValueError, TypeError):
        return {"backup": "", "rowid": 0}


def _write_cursor(backup: str, rowid: int) -> None:
    paths.write_private(cursor_path(), json.dumps({"backup": backup, "rowid": int(rowid)}))


def _message_columns(conn: sqlite3.Connection) -> set[str]:
    return {str(row[1]) for row in conn.execute("PRAGMA table_info(message)")}


def sync(backup: Path | None = None, password: bytes | None = None,
         limit: int = 500) -> dict[str, Any]:
    """Import new M-PESA SMS from a backup; return counts only (no content).

    Off by default: nothing happens unless ``FREEDA_MPESA_IOS_BACKUP`` is set.
    ``backup`` defaults to the newest backup found; ``password`` to
    ``FREEDA_IOS_BACKUP_PASSWORD``. A different backup from the last run resets
    the cursor, so switching phones re-reads from the start.
    """
    empty = {"ok": False, "scanned": 0, "matched": 0, "accepted": 0,
             "duplicates": 0, "balances": 0, "cursor": 0}
    if not enabled():
        return {**empty, "reason": "off (set FREEDA_MPESA_IOS_BACKUP=1)"}
    if backup is None:
        chosen = newest_backup()
        if chosen is None:
            return {**empty, "reason": "no iOS backup found"}
        backup = chosen["path"]
    if password is None:
        raw = os.environ.get(ENV_PASSWORD)
        password = raw.encode("utf-8") if raw else None

    temp_dir = tempfile.mkdtemp(prefix="freeda-ios-sms-")
    sms_db = Path(temp_dir) / "sms.db"
    try:
        try:
            info = extract_sms_db(backup, sms_db, password)
        except (BackupError, OSError) as exc:
            return {**empty, "reason": str(exc)}
        cursor = _read_cursor()
        if cursor["backup"] != backup.name:
            cursor = {"backup": backup.name, "rowid": 0}
        con = sqlite3.connect(f"file:{sms_db}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        try:
            columns = _message_columns(con)
            service = "m.service" if "service" in columns else "NULL AS service"
            body = "m.attributedBody AS attributed" if "attributedBody" in columns else "NULL AS attributed"
            rows = con.execute(
                f"""SELECT m.ROWID AS rowid, COALESCE(h.id, '') AS sender,
                           m.is_from_me AS is_from_me, m.text AS text,
                           {body}, m.date AS date, {service}
                      FROM message m
                      LEFT JOIN handle h ON h.ROWID = m.handle_id
                     WHERE m.ROWID > ?
                     ORDER BY m.ROWID
                     LIMIT ?""",
                (cursor["rowid"], max(1, int(limit))),
            ).fetchall()
        finally:
            con.close()

        matched = accepted = duplicates = balances = 0
        highest = cursor["rowid"]
        for row in rows:
            highest = max(highest, int(row["rowid"]))
            if row["is_from_me"]:
                continue
            text = str(row["text"] or "").strip()
            if not text:
                text = mpesa_messages.decode_attributed(row["attributed"]).strip()
            counts = mpesa_messages.ingest_message(
                str(row["sender"] or ""), text, mpesa_messages._apple_ms(row["date"]))
            matched += counts["matched"]
            accepted += counts["accepted"]
            duplicates += counts["duplicate"]
            balances += counts["balances"]
        if highest > cursor["rowid"]:
            _write_cursor(backup.name, highest)
        return {"ok": True, "scanned": len(rows), "matched": matched,
                "accepted": accepted, "duplicates": duplicates,
                "balances": balances, "cursor": highest,
                "backup": backup.name, "encrypted": info["encrypted"], "size": info["size"]}
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# CLI: list backups, or run one import
# ---------------------------------------------------------------------------
def _resolve_password(from_stdin: bool) -> bytes | None:
    raw = os.environ.get(ENV_PASSWORD)
    if raw:
        return raw.encode("utf-8")
    if from_stdin or not sys.stdin.isatty():
        line = sys.stdin.readline().rstrip("\n")
        return line.encode("utf-8") if line else None
    typed = getpass.getpass("Backup passphrase: ")
    return typed.encode("utf-8") if typed else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mpesa_ios_backup",
                                     description="Import M-PESA SMS from a local iPhone backup.")
    parser.add_argument("--list", action="store_true", help="list backups and exit")
    parser.add_argument("--backup", help="backup folder (default: the newest one)")
    parser.add_argument("--password-stdin", action="store_true",
                        help="read the passphrase from the first line of stdin")
    parser.add_argument("--limit", type=int, default=500, help="max rows to read this run")
    args = parser.parse_args(argv)

    if args.list:
        found = list_backups()
        if not found:
            print("No iOS backups found.")
            return 0
        for item in found:
            kind = "encrypted" if item["encrypted"] else "plain"
            label = " ".join(part for part in (item["product"], item["version"]) if part)
            print(f"{item['udid']}  {kind}  {label}  {item['last_backup']}  {item['path']}")
        return 0

    if not enabled():
        print("iOS backup import is off. Set FREEDA_MPESA_IOS_BACKUP=1 to enable it.", file=sys.stderr)
        return 2
    backup = Path(os.path.expanduser(args.backup)) if args.backup else None
    password = _resolve_password(args.password_stdin)
    result = sync(backup=backup, password=password, limit=args.limit)
    if not result["ok"]:
        print(f"Import skipped: {result['reason']}", file=sys.stderr)
        return 1
    print(f"Backup {result['backup']}: scanned {result['scanned']}, "
          f"matched {result['matched']}, new {result['accepted']}, "
          f"already stored {result['duplicates']}, balances {result['balances']}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
