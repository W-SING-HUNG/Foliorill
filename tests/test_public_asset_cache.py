"""Content validation for the static web shell, never for personal archives."""
import hashlib
import os
from pathlib import Path
import tempfile
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.main import app
from app.static_assets import PublicAssets


class AssetCacheTests(unittest.TestCase):
    def test_release_bytes_not_file_date_determine_validator(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory, "logo.svg")
            target.write_bytes(b"one")
            server = FastAPI()
            server.mount("/assets", PublicAssets(directory=directory))
            with TestClient(server) as client:
                first = client.get("/assets/logo.svg")
                tag = first.headers["etag"]
                self.assertEqual(tag, '"' + hashlib.sha256(b"one").hexdigest() + '"')
                for variant in (tag, "W/" + tag, '"other", W/' + tag, "*"):
                    reused = client.get("/assets/logo.svg", headers={"If-None-Match": variant})
                    self.assertEqual((reused.status_code, reused.content, reused.headers["etag"]), (304, b"", tag))
                stamp = target.stat().st_mtime_ns
                replacement = Path(directory, "replacement")
                replacement.write_bytes(b"two")
                os.utime(replacement, ns=(stamp, stamp))
                os.replace(replacement, target)
                changed = client.get("/assets/logo.svg", headers={"If-None-Match": tag})
                self.assertEqual((changed.status_code, changed.content), (200, b"two"))
                self.assertNotEqual(changed.headers["etag"], tag)

    def test_document_and_private_responses_cannot_be_reused(self):
        with TestClient(app) as client:
            for route in ("/", "/assets/index.html", "/api/items"):
                result = client.get(route, headers={"If-None-Match": "*"}, follow_redirects=False)
                self.assertNotEqual(result.status_code, 304)
                self.assertIn("no-store", result.headers["cache-control"])
            first = client.get("/assets/mark.svg")
            head = client.head("/assets/mark.svg")
            self.assertEqual((head.content, head.headers["etag"]), (b"", first.headers["etag"]))
            self.assertEqual(int(head.headers["content-length"]), len(first.content))
