"""Source distribution reproducibility and selection."""
import hashlib
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile
from scripts.package_release import MANIFEST, build, sources


class SourceReleaseTests(unittest.TestCase):
    def make_source(self, top):
        root = top / "example"
        (root / "deploy").mkdir(parents=True)
        (root / "package.json").write_text('{"version":"1.2.0"}', encoding="utf-8")
        (root / "README.md").write_text("Example\n", encoding="utf-8")
        (root / MANIFEST).write_text("README.md\ndeploy/source-files.txt\npackage.json\n", encoding="utf-8")
        return root

    def test_explicit_selection_reproducibility_and_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            top = Path(tmp)
            root = self.make_source(top)
            (root / ".env").write_text("EXAMPLE=local", encoding="utf-8")
            (root / "local.sqlite3").write_bytes(b"Private data")
            a, sha, count = build(root, top / "a")
            b, sha2, _ = build(root, top / "b")
            self.assertEqual((sha, count), (sha2, 3))
            self.assertEqual(a.read_bytes(), b.read_bytes())
            self.assertEqual(hashlib.sha256(a.read_bytes()).hexdigest(), sha)
            self.assertEqual(Path(str(a) + ".sha256").read_text(), f"{sha}  {a.name}\n")
            with ZipFile(a) as z:
                self.assertEqual(z.namelist(), ["foliorill-1.2.0/" + n for n in sources(root)])
            with self.assertRaises(ValueError):
                build(root, top / "a")
            with self.assertRaises(ValueError):
                build(root, root / "artifacts")

    def test_compact_contains_identical_source_and_has_own_checksum(self):
        with tempfile.TemporaryDirectory() as tmp:
            top = Path(tmp)
            root = self.make_source(top)
            (root / "README.md").write_bytes(b"portable documents " * 1000)
            canonical, _, nc = build(root, top / "releases")
            compact, checksum, cc = build(root, top / "releases", compact=True)
            self.assertEqual(nc, cc)
            self.assertLess(compact.stat().st_size, canonical.stat().st_size)
            self.assertEqual(hashlib.sha256(compact.read_bytes()).hexdigest(), checksum)
            with ZipFile(canonical) as a, ZipFile(compact) as b:
                self.assertEqual(a.namelist(), b.namelist())
                for name in a.namelist():
                    self.assertEqual(a.read(name), b.read(name))

    def test_existing_source_manifest(self):
        root = Path(__file__).resolve().parents[1]
        files = sources(root)
        for required in (".github/workflows/ci.yml", "app/main.py", "LICENSE", MANIFEST, "web/app.js", "scripts/package_release.py"):
            self.assertIn(required, files)

    def test_invalid_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.make_source(Path(tmp))
            for bad in ["../outside", "/outside", "web\\data", "web/./file", "C:/data", "web//file"]:
                (root / MANIFEST).write_text("\n".join(sorted([MANIFEST, "package.json", bad])) + "\n", encoding="utf-8")
                with self.subTest(name=bad), self.assertRaises(ValueError):
                    sources(root)
