"""Source distribution reproducibility and selection."""
import hashlib
from pathlib import Path
import shutil
import subprocess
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

    @staticmethod
    def git(root, *args):
        return subprocess.run(
            ["git", "-C", str(root), "-c", "user.name=Example Maintainer",
             "-c", "user.email=maintainer@example.invalid", "-c", "commit.gpgSign=false",
             *args], check=True, capture_output=True,
        ).stdout

    def make_committed_source(self, top):
        root = self.make_source(top)
        self.git(root, "init", "--quiet")
        self.git(root, "config", "core.autocrlf", "false")
        self.git(root, "add", ".")
        self.git(root, "commit", "--quiet", "-m", "Document the example")
        return root, self.git(root, "rev-parse", "HEAD").strip().decode("ascii")

    @unittest.skipUnless(shutil.which("git"), "Git is needed for commit-based packaging")
    def test_release_commit_ignores_index_worktree_and_untracked_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            top = Path(tmp)
            root, commit = self.make_committed_source(top)
            clean, clean_sha, _ = build(root, top / "clean")
            original = self.git(root, "show", commit + ":README.md")
            (root / "README.md").write_bytes(b"Staged changes")
            self.git(root, "add", "README.md")
            (root / "README.md").write_bytes(b"Unstaged changes")
            (root / "package.json").write_bytes(b'{"version":"9.9.9"}')
            (root / MANIFEST).write_bytes(b"Local draft manifest")
            (root / ".env").write_bytes(b"Local example")

            archived, digest, count = build(root, top / "pinned", from_commit=commit)
            self.assertEqual((count, digest, archived.read_bytes()), (3, clean_sha, clean.read_bytes()))
            self.assertEqual(archived.name, "Foliorill-1.2.0-source.zip")
            with ZipFile(archived) as z:
                self.assertEqual(z.read("foliorill-1.2.0/README.md"), original)
                self.assertNotIn("foliorill-1.2.0/.env", z.namelist())

    @unittest.skipUnless(shutil.which("git"), "Git is needed for commit-based packaging")
    def test_release_commit_requires_regular_files_exact_tree_and_full_commit_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            top = Path(tmp)
            root, commit = self.make_committed_source(top)
            tree = self.git(root, "rev-parse", "HEAD^{tree}").strip().decode("ascii")
            for bad in ("HEAD", commit[:12], tree):
                with self.subTest(ref=bad), self.assertRaises(ValueError):
                    build(root, top / "bad", from_commit=bad)
            (root / "extra.txt").write_bytes(b"Unlisted file")
            self.git(root, "add", "extra.txt")
            self.git(root, "commit", "--quiet", "-m", "Add an unlisted file")
            extra = self.git(root, "rev-parse", "HEAD").strip().decode("ascii")
            with self.assertRaisesRegex(ValueError, "manifest differ"):
                build(root, top / "extra", from_commit=extra)
            blob = self.git(root, "rev-parse", "HEAD:extra.txt").strip().decode("ascii")
            self.git(root, "update-index", "--cacheinfo", f"120000,{blob},extra.txt")
            self.git(root, "commit", "--quiet", "-m", "Reference a link")
            linked = self.git(root, "rev-parse", "HEAD").strip().decode("ascii")
            with self.assertRaisesRegex(ValueError, "regular source"):
                build(root, top / "link", from_commit=linked)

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
