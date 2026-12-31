"""Whole-instance backup checks, including committed-original completeness."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from fastapi.testclient import TestClient
from app.main import app

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'backup.py'
PDF = b'%PDF-1.4\n1 0 obj\n<< >>\nendobj\n%%EOF\n'
EMAIL = 'fixture-backup@example.test'
PASSWORD = 'Synthetic house key 42!'


class BackupTest(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory(prefix='物续笺 backup ')
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name)
        self.data = self.root / 'data'
        with patch.dict(os.environ, {'FOLIORILL_DATA': str(self.data), 'FOLIORILL_VERIFY_EMAIL': '0',
                                     'FOLIORILL_PUBLIC_ORIGIN': '', 'FOLIORILL_SECURE_COOKIES': '0'}):
            with TestClient(app) as client:
                r = client.post('/api/auth/register', json={'email': EMAIL, 'name': '样例账户', 'password': PASSWORD})
                self.assertEqual(r.status_code, 201, r.text)
                r = client.post('/api/items', json={'name': '保温杯', 'notes': '保留维修记录'})
                self.assertEqual(r.status_code, 201, r.text)
                self.path = '/api/items/' + r.json()['item']['id']
                r = client.post(self.path + '/attachments', files={'file': ('租购凭据.pdf', PDF, 'application/pdf')})
                self.assertEqual(r.status_code, 201, r.text)
                self.doc_id = r.json()['item']['attachments'][0]['id']
        self.doc_name = 'item-files/' + self.doc_id + '.bin'
        self.doc = self.data / self.doc_name
        self.archive = self.root / '物续笺.zip'

    def call(self, *args, ok=True):
        result = subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True, encoding='utf-8', errors='replace')
        if ok:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue('Foliorill:' in result.stderr or 'backup.py create: error:' in result.stderr, result.stderr)
        return result

    def create(self):
        self.call('create', self.data, self.archive, '--service-stopped')

    def rewrite(self, name, changes, recalculate):
        """Build legacy or damaged archives without the current writer's protections."""
        modified = self.root / name
        with zipfile.ZipFile(self.archive) as src:
            files = {key: src.read('data/' + key) for key in json.loads(src.read('manifest.json'))['files']}
            manifest = json.loads(src.read('manifest.json'))
        for key, value in changes.items():
            if value is None:
                files.pop(key)
                if recalculate:
                    manifest['files'].pop(key)
            else:
                files[key] = value
                if recalculate:
                    manifest['files'][key] = {'size': len(value), 'sha256': hashlib.sha256(value).hexdigest()}
        with zipfile.ZipFile(modified, 'w') as dst:
            for key, value in files.items():
                dst.writestr('data/' + key, value)
            dst.writestr('manifest.json', json.dumps(manifest))
        return modified

    def rejects_archive(self, archive, destination):
        self.call('verify', archive, '--scratch-dir', self.root, ok=False)
        self.call('restore', archive, destination, ok=False)
        self.assertFalse(destination.exists())
        self.assertEqual(list(self.root.glob('.foliorill-verify-*')), [])
        self.assertEqual(list(self.root.glob('.foliorill-restore-*')), [])

    def test_roundtrip_real_account(self):
        (self.data / 'item-files' / '.upload-abandoned').write_bytes(b'not committed')
        (self.data / 'item-files' / ('a' * 32 + '.bin')).write_bytes(b'old orphan')
        (self.data / 'unmanaged.txt').write_text('not application data', encoding='utf-8')
        self.create()
        with zipfile.ZipFile(self.archive) as z:
            self.assertEqual(set(z.namelist()), {'manifest.json', 'data/foliorill.sqlite3', 'data/' + self.doc_name})
        self.call('verify', self.archive, '--scratch-dir', self.root)
        self.assertEqual(list(self.root.glob('.foliorill-verify-*')), [])
        dest = self.root / 'recovered'
        self.call('restore', self.archive, dest)
        self.assertEqual((dest / self.doc_name).read_bytes(), PDF)
        self.assertFalse((dest / 'unmanaged.txt').exists())
        with patch.dict(os.environ, {'FOLIORILL_DATA': str(dest), 'FOLIORILL_VERIFY_EMAIL': '0',
                                     'FOLIORILL_PUBLIC_ORIGIN': '', 'FOLIORILL_SECURE_COOKIES': '0'}):
            with TestClient(app) as client:
                r = client.post('/api/auth/login', json={'email': EMAIL, 'password': PASSWORD})
                self.assertEqual(r.status_code, 200, r.text)
                self.assertEqual(client.get(self.path).json()['item']['name'], '保温杯')
                self.assertEqual(client.get(self.path + '/attachments/' + self.doc_id).content, PDF)
        self.call('restore', self.archive, dest, ok=False)
        self.call('create', self.data, self.archive, '--service-stopped', ok=False)

    def test_pending_original_cleanup_is_not_restored_as_a_live_file(self):
        # Simulate interruption immediately after the database commits deletion.
        with contextlib.closing(sqlite3.connect(self.data / 'foliorill.sqlite3')) as c, c:
            c.execute('PRAGMA foreign_keys=ON')
            c.execute('DELETE FROM item_attachments WHERE id=?',(self.doc_id,))
            self.assertEqual(c.execute('SELECT id FROM item_discard_queue').fetchall(),[(self.doc_id,)])
        self.assertEqual(self.doc.read_bytes(),PDF)
        self.create()
        with zipfile.ZipFile(self.archive) as z:
            self.assertEqual(set(z.namelist()), {'manifest.json','data/foliorill.sqlite3'})
        self.call('verify',self.archive)
        dest=self.root/'pending-restored'
        self.call('restore',self.archive,dest)
        self.assertFalse((dest/self.doc_name).exists())
        with patch.dict(os.environ, {'FOLIORILL_DATA': str(dest), 'FOLIORILL_VERIFY_EMAIL': '0',
                                     'FOLIORILL_PUBLIC_ORIGIN': '', 'FOLIORILL_SECURE_COOKIES': '0'}):
            with TestClient(app) as client:
                self.assertEqual(client.post('/api/auth/login',json={'email':EMAIL,'password':PASSWORD}).status_code,200)
                self.assertEqual(client.get(self.path+'/attachments/'+self.doc_id).status_code,404)
                self.assertEqual(client.get(self.path).json()['item']['attachments'],[])
                self.assertEqual(client.get('/api/health').status_code,200)
            with contextlib.closing(sqlite3.connect(dest/'foliorill.sqlite3')) as c:
                self.assertEqual(c.execute('SELECT count(*) FROM item_discard_queue').fetchone()[0],0)
        # Verification and recovery don't touch the stopped source.
        self.assertEqual(self.doc.read_bytes(),PDF)

    def test_fails_on_missing_or_truncated_committed_original(self):
        self.doc.unlink()
        self.call('create', self.data, self.archive, '--service-stopped', ok=False)
        self.assertFalse(self.archive.exists())
        self.doc.write_bytes(PDF[:-1])
        self.call('create', self.data, self.archive, '--service-stopped', ok=False)
        self.assertFalse(self.archive.exists())
        self.assertEqual(list(self.root.glob('.foliorill-*')), [])

    def test_detects_changed_original_even_when_size_and_archive_checksum_agree(self):
        # An ordinary API upload without a retry key still records the exact source bytes.
        self.create()
        changed = PDF.replace(b'1 0 obj', b'2 0 obj')
        self.assertNotEqual(changed, PDF)
        self.assertEqual(len(changed), len(PDF))
        self.doc.write_bytes(changed)
        invalid = self.root / 'changed-original.zip'
        failed = self.call('create', self.data, invalid, '--service-stopped', ok=False)
        self.assertIn(self.doc_name, failed.stderr)
        self.assertNotIn(EMAIL, failed.stderr)
        self.assertFalse(invalid.exists())
        self.assertEqual(self.doc.read_bytes(), changed)
        self.rejects_archive(self.rewrite('changed-manifest.zip', {self.doc_name: changed}, True), self.root / 'wrong-original')
        self.call('verify', self.archive)

    def test_legacy_receipt_provenance_and_unknown_originals(self):
        # A stopped pre-upgrade database can be backed up directly, without migrations.
        digest = hashlib.sha256(PDF).hexdigest()
        item_id = self.path.rsplit('/', 1)[-1]
        with contextlib.closing(sqlite3.connect(self.data / 'foliorill.sqlite3')) as db, db:
            db.execute('ALTER TABLE item_attachments DROP COLUMN content_sha256')
            db.execute('INSERT INTO item_receipt_uploads(item_id,upload_key,attachment_id,upload_digest) VALUES (?,?,?,?)',
                       (item_id, 'a' * 32, self.doc_id, digest))
        self.create()
        changed = PDF.replace(b'1 0 obj', b'2 0 obj')
        self.doc.write_bytes(changed)
        self.call('create', self.data, self.root / 'wrong.zip', '--service-stopped', ok=False)
        self.rejects_archive(self.rewrite('old-altered.zip', {self.doc_name: changed}, True), self.root / 'bad-old')
        with patch.dict(os.environ, {'FOLIORILL_DATA': str(self.data)}):
            with TestClient(app):
                with contextlib.closing(sqlite3.connect(self.data / 'foliorill.sqlite3')) as db:
                    saved = db.execute('SELECT content_sha256 FROM item_attachments WHERE id=?',(self.doc_id,)).fetchone()[0]
                    self.assertEqual(saved, digest)  # Migrated from upload, never from disk.
        with contextlib.closing(sqlite3.connect(self.data / 'foliorill.sqlite3')) as db, db:
            db.execute('ALTER TABLE item_attachments DROP COLUMN content_sha256')
            db.execute('DROP TRIGGER item_remember_removed_upload')
            db.execute('DROP TABLE item_receipt_uploads')
        legacy = self.root / 'untracked.zip'
        self.call('create', self.data, legacy, '--service-stopped')
        self.call('verify', legacy)
        with patch.dict(os.environ, {'FOLIORILL_DATA': str(self.data)}):
            with TestClient(app):
                with contextlib.closing(sqlite3.connect(self.data / 'foliorill.sqlite3')) as db:
                    self.assertIsNone(db.execute('SELECT content_sha256 FROM item_attachments WHERE id=?',(self.doc_id,)).fetchone()[0])

    def test_rejects_valid_manifest_missing_an_original(self):
        self.create()
        bad = self.rewrite('missing-original.zip', {self.doc_name: None}, True)
        self.rejects_archive(bad, self.root / 'missing')
        wrong = self.rewrite('wrong-size.zip', {self.doc_name: PDF[:-1]}, True)
        self.rejects_archive(wrong, self.root / 'wrong-size')

    def test_rejects_corruption_and_invalid_database_relations(self):
        self.create()
        damaged = self.rewrite('changed.zip', {self.doc_name: PDF[:-1] + b'!'}, False)
        self.rejects_archive(damaged, self.root / 'mismatch')
        with contextlib.closing(sqlite3.connect(self.data / 'foliorill.sqlite3')) as c:
            c.execute('PRAGMA foreign_keys=OFF')
            c.execute("UPDATE item_attachments SET item_id='missing-parent'")
            c.commit()
        other = self.root / 'invalid-db.zip'
        self.call('create', self.data, other, '--service-stopped', ok=False)
        self.assertFalse(other.exists())
        snapshot = self.root / 'legacy-invalid.sqlite3'
        with contextlib.closing(sqlite3.connect(self.data / 'foliorill.sqlite3')) as src, contextlib.closing(sqlite3.connect(snapshot)) as dst:
            src.backup(dst)
        bad_db = self.rewrite('invalid-relationship.zip', {'foliorill.sqlite3': snapshot.read_bytes()}, True)
        self.rejects_archive(bad_db, self.root / 'invalid-relationship')

    def test_accepts_legacy_extras_without_resurrecting_them(self):
        self.create()
        legacy = self.rewrite('legacy.zip', {'item-files/.upload-old': b'old partial',
                                            'item-files/' + 'f' * 32 + '.bin': b'deleted original',
                                            'operator-private.txt': b'unrelated data'}, True)
        self.call('verify', legacy, '--scratch-dir', self.root)
        dest = self.root / 'legacy-restored'
        self.call('restore', legacy, dest)
        self.assertEqual((dest / self.doc_name).read_bytes(), PDF)
        self.assertEqual(set(p.name for p in (dest / 'item-files').iterdir()), {self.doc.name})
        self.assertFalse((dest / 'operator-private.txt').exists())
        unsafe = self.rewrite('unsafe.zip', {'../escape.txt': b'must not extract'}, True)
        self.rejects_archive(unsafe, self.root / 'unsafe')
        self.assertFalse((self.root / 'escape.txt').exists())

    def test_refuses_non_product_database_and_unconfirmed_source(self):
        self.call('create', self.data, self.archive, ok=False)
        other = self.root / 'bare-db'
        other.mkdir()
        with contextlib.closing(sqlite3.connect(other / 'foliorill.sqlite3')) as c:
            c.execute('CREATE TABLE fake(name TEXT)')
            c.commit()
        self.call('create', other, self.archive, '--service-stopped', ok=False)
        self.assertFalse(self.archive.exists())


if __name__ == '__main__':
    unittest.main()
