"""Valid common image encodings and bounded historical original envelopes."""
import base64
import hashlib
import json
from pathlib import Path
import struct
import unittest
import zlib

from app.portable_values import original_envelope

FIXTURES = json.loads((Path(__file__).parent / "portable-original-fixtures.json").read_text("utf-8"))["images"]
TAIL = b"synthetic historical notes\xff\xd9\x00IEND\x00RIFFWEBP"


class PortableOriginalEnvelopes(unittest.TestCase):
    def test_real_encodings_and_historical_tails(self):
        for row in FIXTURES:
            with self.subTest(name=row["name"]):
                data = base64.b64decode(row["bytes_base64"], validate=True)
                self.assertEqual(hashlib.sha256(data).hexdigest(), row["sha256"])
                self.assertEqual(original_envelope(data, row["mime"]), len(data))
                self.assertEqual(original_envelope(data + TAIL, row["mime"]), len(data))
                self.assertIsNone(original_envelope(data[:-2], row["mime"]))

    def test_corruption_and_mime_boundaries(self):
        originals = {r["name"]:base64.b64decode(r["bytes_base64"], validate=True) for r in FIXTURES}
        png = originals["png-rgb-metadata.png"]
        corrupted = bytearray(png); corrupted[29] ^= 1
        self.assertIsNone(original_envelope(bytes(corrupted), "image/png"))
        oversized = bytearray(png)
        oversized[16:24] = struct.pack(">II", 100000, 100000)
        oversized[29:33] = struct.pack(">I", zlib.crc32(oversized[12:29]) & 0xffffffff)
        self.assertIsNone(original_envelope(bytes(oversized), "image/png"))
        self.assertIsNone(original_envelope(b"\xff\xd8not an image\xff\xd9", "image/jpeg"))
        self.assertIsNone(original_envelope(originals["jpeg-baseline.jpg"], "image/png"))
        self.assertIsNone(original_envelope(originals["webp-lossy.webp"], "image/jpeg"))
        self.assertIsNone(original_envelope(b"", "image/png"))
