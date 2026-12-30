#!/usr/bin/env python3
"""Archive, verify and restore a stopped Foliorill instance using the standard library."""
import argparse
import contextlib
import datetime
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sqlite3
import stat
import tempfile
import zipfile

FORMAT = 'foliorill-backup/1'
DB = 'foliorill.sqlite3'
MANIFEST = 'manifest.json'
STORAGE = 'item-files'
CHUNK = 1024 * 1024
CORE_TABLES = {'users', 'auth_sessions', 'items', 'item_events', 'item_attachments',
               'item_import_batches', 'passports', 'pass_receipts', 'calendar_links'}
ATTACHMENT_ID = re.compile(r'[a-f0-9]{32}\Z')
SHA256 = re.compile(r'[a-f0-9]{64}\Z')


def copy_hash(src, dst=None):
    digest = hashlib.sha256()
    count = 0
    while block := src.read(CHUNK):
        digest.update(block)
        count += len(block)
        if dst is not None:
            dst.write(block)
    return {'size': count, 'sha256': digest.hexdigest()}


def safe_name(name):
    p = PurePosixPath(name)
    if (not p.parts or p.is_absolute() or '..' in p.parts or '\\' in name
            or any(':' in part or part in {'.', ''} for part in p.parts)
            or name != p.as_posix() or any(ord(char) < 32 for char in name)):
        raise ValueError('Invalid archive path')
    return p


def new_path(path):
    # Resolve the parent, not the leaf: a dangling symlink is not an available name.
    path = path.expanduser().absolute()
    return path.parent.resolve() / path.name


def database_files(snapshot):
    """Inspect a standalone SQLite snapshot, then return all committed original files."""
    uri = snapshot.resolve().as_uri() + '?mode=ro&immutable=1'
    with contextlib.closing(sqlite3.connect(uri, uri=True)) as conn:
        conn.execute('PRAGMA trusted_schema=OFF')
        if conn.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
            raise ValueError('Database integrity check did not pass')
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        if not CORE_TABLES <= tables:
            raise ValueError('Database is missing required Foliorill tables')
        if conn.execute('PRAGMA foreign_key_check').fetchone() is not None:
            raise ValueError('Database contains an invalid record reference')
        required = {}
        # Older snapshots may predate either upload receipts or stored file digests.
        columns = {r[1] for r in conn.execute('PRAGMA table_info(item_attachments)')}
        digest_sql = 'a.content_sha256' if 'content_sha256' in columns else 'NULL'
        has_receipts = 'item_receipt_uploads' in tables
        receipt_sql = 'u.upload_digest' if has_receipts else 'NULL'
        join = (' LEFT JOIN item_receipt_uploads u ON u.attachment_id=a.id AND u.item_id=a.item_id'
                if has_receipts else '')
        rows = conn.execute(f'SELECT a.id,a.size,{digest_sql},{receipt_sql} FROM item_attachments a' + join)
        for ident, size, content_digest, receipt_digest in rows:
            if (not isinstance(ident, str) or not ATTACHMENT_ID.fullmatch(ident)
                    or type(size) is not int or size <= 0):
                raise ValueError('Database contains an invalid attachment record')
            digests = [d for d in (content_digest, receipt_digest) if d is not None]
            if (any(not isinstance(d, str) or not SHA256.fullmatch(d) for d in digests)
                    or len(set(digests)) > 1):
                raise ValueError('An original has conflicting or invalid upload checksums')
            required[f'{STORAGE}/{ident}.bin'] = (size, digests[0] if digests else None)
        return required


def make_backup(data, archive):
    data, archive = data.expanduser().resolve(), new_path(archive)
    if archive.is_relative_to(data):
        raise ValueError('Choose an archive outside the data directory')
    source_db = data / DB
    if not source_db.is_file() or source_db.is_symlink():
        raise ValueError(f'Data directory must contain a regular {DB} file')
    if archive.exists() or archive.is_symlink():
        raise ValueError('Choose a new archive name')
    if any((data / name).is_symlink() for name in (STORAGE, DB + '-wal', DB + '-shm', DB + '-journal')):
        raise ValueError('Data directory contains a symbolic link in managed storage')
    archive.parent.mkdir(parents=True, exist_ok=True)
    manifest = {'format': FORMAT, 'created_at': datetime.datetime.now(datetime.timezone.utc).isoformat(), 'files': {}}
    fd, partial = tempfile.mkstemp(prefix='.foliorill-', dir=archive.parent)
    os.close(fd)
    temp = Path(partial)
    try:
        with tempfile.TemporaryDirectory() as scratch:
            snapshot = Path(scratch) / DB
            with contextlib.closing(sqlite3.connect(source_db.as_uri() + '?mode=ro', uri=True)) as src, contextlib.closing(sqlite3.connect(snapshot)) as dst:
                src.backup(dst)
            required = database_files(snapshot)
            # Only the database and committed referenced originals belong to a backup.
            # Abandoned uploads and deleted files must not be carried forward.
            files = [(DB, snapshot)] + [(name, data.joinpath(*safe_name(name).parts)) for name in sorted(required)]
            with zipfile.ZipFile(temp, 'w', zipfile.ZIP_DEFLATED, compresslevel=3) as z:
                for name, p in files:
                    if p.is_symlink() or not p.is_file():
                        raise ValueError('A committed attachment is missing or not a regular file')
                    if name != DB and p.stat().st_size != required[name][0]:
                        raise ValueError('A committed attachment size differs from its database record')
                    with p.open('rb') as src, z.open('data/' + name, 'w', force_zip64=True) as dst:
                        observed = copy_hash(src, dst)
                    if name != DB:
                        size, upload_digest = required[name]
                        if observed['size'] != size:
                            raise ValueError('A committed attachment changed during backup')
                        if upload_digest is not None and observed['sha256'] != upload_digest:
                            raise ValueError(f'{name}: original differs from its upload checksum; preserve the data and use a known-good copy')
                    manifest['files'][name] = observed
                z.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=2))
        with temp.open('rb+') as stream:
            os.fsync(stream.fileno())
        # Publish only the completed archive; hard links never replace an existing file.
        os.link(temp, archive)
    finally:
        temp.unlink(missing_ok=True)
    return len(manifest['files'])


def unique_dict(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError('Backup manifest contains duplicate keys')
        value[key] = item
    return value


def inspect_manifest(z):
    if z.getinfo(MANIFEST).file_size > 16 * CHUNK:
        raise ValueError('Backup file list is too large')
    manifest = json.loads(z.read(MANIFEST), object_pairs_hook=unique_dict)
    if not isinstance(manifest, dict) or manifest.get('format') != FORMAT:
        raise ValueError('Not a Foliorill backup')
    files = manifest.get('files')
    if not isinstance(files, dict) or DB not in files:
        raise ValueError('Backup is missing its database snapshot')
    if len(z.infolist()) != len(files) + 1 or set(z.namelist()) != {MANIFEST, *('data/' + p for p in files)}:
        raise ValueError('Archive does not match its file list')
    for name, expected in files.items():
        safe_name(name)
        if (not isinstance(expected, dict) or set(expected) != {'size', 'sha256'}
                or type(expected['size']) is not int or expected['size'] < 0
                or not isinstance(expected['sha256'], str) or not SHA256.fullmatch(expected['sha256'])):
            raise ValueError('Invalid file checksum record')
        info = z.getinfo('data/' + name)
        if stat.S_ISLNK(info.external_attr >> 16) or info.is_dir() or info.file_size != expected['size']:
            raise ValueError('Unexpected file in backup')
    return files


def check_entry(z, name, expected, target=None):
    with z.open('data/' + name) as src:
        if target is None:
            observed = copy_hash(src)
        else:
            fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(fd, 'wb') as out:
                observed = copy_hash(src, out)
        if observed != expected:
            raise ValueError('File checksum does not match')


def extract_verified(archive, staging):
    """Restore only managed files into a private empty staging directory."""
    with zipfile.ZipFile(archive, 'r') as z:
        files = inspect_manifest(z)
        if files[DB]['size'] > shutil.disk_usage(staging).free:
            raise ValueError('Not enough disk space for database verification')
        check_entry(z, DB, files[DB], staging / DB)
        required = database_files(staging / DB)
        if any(name not in files or files[name]['size'] != size for name, (size, _) in required.items()):
            raise ValueError('Backup is missing an original or contains an incorrect attachment size')
        for name, (_, digest) in required.items():
            if digest is not None and files[name]['sha256'] != digest:
                raise ValueError(f'{name}: archived original differs from its upload checksum')
        if sum(size for size, _ in required.values()) > shutil.disk_usage(staging).free:
            raise ValueError('Not enough disk space for attachment verification')
        (staging / STORAGE).mkdir(mode=0o700)
        for name, expected in files.items():
            if name == DB:
                continue
            # Older archives could include abandoned uploads or unrelated files. Authenticate
            # their bytes against the manifest, but do not extract them or let paths choose writes.
            target = staging.joinpath(*safe_name(name).parts) if name in required else None
            check_entry(z, name, expected, target)
        return 1 + len(required)


def verify(archive, scratch_dir=None):
    """Exercise the restore checks in a private temporary directory, then remove the copy."""
    with tempfile.TemporaryDirectory(prefix='.foliorill-verify-', dir=scratch_dir) as scratch:
        return extract_verified(archive.expanduser().resolve(), Path(scratch))


def restore(archive, dest):
    archive, dest = archive.expanduser().resolve(), new_path(dest)
    if dest.exists() or dest.is_symlink():
        raise ValueError('Choose a new destination; existing directories are never overwritten')
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.foliorill-restore-', dir=dest.parent) as staging_parent:
        staging = Path(staging_parent) / 'data'
        staging.mkdir(mode=0o700)
        count = extract_verified(archive, staging)
        if dest.exists() or dest.is_symlink():
            raise ValueError('Destination already exists')
        staging.rename(dest)
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    create = sub.add_parser('create', help='Archive the database and its committed original files')
    create.add_argument('data', type=Path)
    create.add_argument('archive', type=Path)
    create.add_argument('--service-stopped', action='store_true', required=True,
                        help='Confirm that all application instances using this data have been stopped')
    check = sub.add_parser('verify', help='Validate a complete restorable copy without keeping it')
    check.add_argument('archive', type=Path)
    check.add_argument('--scratch-dir', type=Path, help='Existing private directory for temporary verification data')
    unpack = sub.add_parser('restore', help='Verify and restore to a new directory')
    unpack.add_argument('archive', type=Path)
    unpack.add_argument('destination', type=Path)
    args = parser.parse_args()
    try:
        if args.command == 'create':
            n = make_backup(args.data, args.archive)
            print(f'{n} managed files archived.')
        elif args.command == 'verify':
            n = verify(args.archive, args.scratch_dir)
            print(f'{n} managed files verified; temporary copy removed.')
        else:
            n = restore(args.archive, args.destination)
            print(f'{n} managed files restored and verified.')
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, sqlite3.Error, zipfile.BadZipFile) as exc:
        parser.exit(1, f'Foliorill: {exc}\n')


if __name__ == '__main__':
    main()
