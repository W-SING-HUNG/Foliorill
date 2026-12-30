"""Create a repeatable source distribution from the reviewed release manifest."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import tempfile
import zipfile

MANIFEST = "deploy/source-files.txt"
DATE = (1980, 1, 1, 0, 0, 0)


def _version(payload: bytes) -> str:
    version = json.loads(payload.decode("utf-8"))["version"]
    if not isinstance(version, str) or not re.fullmatch(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)", version):
        raise ValueError("Expected a three-part release version in package.json")
    return version


def _manifest_names(payload: bytes) -> list[str]:
    lines = payload.decode("utf-8").splitlines()
    if not lines or lines != sorted(set(lines)) or not {MANIFEST, "package.json"}.issubset(lines):
        raise ValueError("Source manifest must be complete, sorted and unique")
    if len({name.casefold() for name in lines}) != len(lines):
        raise ValueError("Source names must be distinct on case-insensitive filesystems")
    for name in lines:
        parts = PurePosixPath(name).parts
        if (not parts or PurePosixPath(name).is_absolute() or name != "/".join(parts) or
                any(p in {".", ".."} or not re.fullmatch(r"[A-Za-z0-9._-]+", p) for p in parts)):
            raise ValueError(f"Invalid manifest path: {name}")
    return lines


def sources(root: Path) -> list[str]:
    manifest = root / MANIFEST
    if manifest.is_symlink() or manifest.parent.is_symlink():
        raise ValueError("The source manifest must be a regular project file")
    lines = _manifest_names(manifest.read_bytes())
    for name in lines:
        path = root
        for part in PurePosixPath(name).parts:
            path /= part
            if path.is_symlink():
                raise ValueError(f"Links are not packaged: {name}")
        if not stat.S_ISREG(path.stat().st_mode):
            raise ValueError(f"Expected a source file: {name}")
    return lines


def check_tracked(root: Path):
    result = subprocess.run(
        ["git", "-C", str(root), "ls-files", "--cached", "-z"], check=True, capture_output=True
    )
    tracked = {part.decode("utf-8") for part in result.stdout.split(b"\x00") if part}
    expected = set(sources(root))
    if tracked != expected:
        raise ValueError("Tracked files and the release manifest differ: " + ", ".join(sorted(tracked ^ expected)))


def _commit_sources(root: Path, commit: str):
    """Read only regular blobs from an exact local Git commit, not the working tree."""
    if not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", commit):
        raise ValueError("Use the full Git commit ID, not a branch or tag name")

    def git(*args):
        return subprocess.run(
            ["git", "--no-replace-objects", "-C", str(root), *args],
            check=True, capture_output=True,
        ).stdout

    if git("cat-file", "-t", commit).strip() != b"commit":
        raise ValueError("The release ID must identify a Git commit")

    entries = {}
    for entry in git("ls-tree", "-rz", "--full-tree", commit).split(b"\0"):
        if not entry:
            continue
        metadata, raw_name = entry.split(b"\t", 1)
        mode, kind, oid = metadata.split()
        name = raw_name.decode("utf-8")
        if mode not in (b"100644", b"100755") or kind != b"blob":
            raise ValueError(f"Not a regular source file in the release commit: {name}")
        entries[name] = oid.decode("ascii")

    def read_source(name):
        return git("cat-file", "blob", entries[name])

    if MANIFEST not in entries:
        raise ValueError("The release commit does not contain a source manifest")
    names = _manifest_names(read_source(MANIFEST))
    if set(names) != entries.keys():
        raise ValueError("The release commit and source manifest differ: " +
                         ", ".join(sorted(set(names) ^ entries.keys())))
    return names, read_source


def build(root: Path, dest: Path, *, compact: bool = False, from_commit: str | None = None):
    root = root.resolve()
    dest = dest.resolve()
    if dest.is_relative_to(root):
        raise ValueError("Choose an output directory outside the source tree")
    if from_commit is None:
        names = sources(root)
        def read_source(name):
            return (root / name).read_bytes()
    else:
        names, read_source = _commit_sources(root, from_commit)
    version = _version(read_source("package.json"))
    prefix = f"foliorill-{version}/"
    label = "-compact" if compact else ""
    archive = dest / f"Foliorill-{version}-source{label}.zip"
    digest_file = dest / (archive.name + ".sha256")
    dest.mkdir(parents=True, exist_ok=True)
    if archive.exists() or digest_file.exists():
        raise ValueError("A release with this name already exists; select a new output directory")
    with tempfile.TemporaryDirectory(prefix=".foliorill-release-", dir=dest) as tmp:
        zip_path = Path(tmp) / archive.name
        with zipfile.ZipFile(zip_path, "x") as z:
            for name in names:
                info = zipfile.ZipInfo(prefix + name, DATE)
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                # Stored entries keep release bytes identical across zlib implementations.
                payload = read_source(name)
                if compact:
                    z.writestr(info, payload, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
                else:
                    z.writestr(info, payload, compress_type=zipfile.ZIP_STORED)
        with zipfile.ZipFile(zip_path) as z:
            if z.testzip() is not None or z.namelist() != [prefix + n for n in names]:
                raise ValueError("Source archive integrity check failed")
        with zip_path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        checksum = Path(tmp) / digest_file.name
        checksum.write_bytes(f"{digest}  {archive.name}\n".encode("ascii"))
        # Publish only complete files, and never replace another copy.
        os.link(zip_path, archive)
        try:
            os.link(checksum, digest_file)
        except OSError:
            archive.unlink()
            raise
    return archive, digest, len(names)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compact", action="store_true", help="Create a smaller, directly extractable ZIP with the same source files (standard DEFLATE).")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--check-tracked", action="store_true", help="Compare working-tree manifest names with the Git index")
    source.add_argument("--from-commit", metavar="FULL_SHA", help="Package the manifest and source bytes from this exact local Git commit")
    parser.add_argument("output", type=Path, help="New release files are created in this directory")
    args = parser.parse_args()
    try:
        root = Path(__file__).resolve().parents[1]
        if args.check_tracked:
            check_tracked(root)
        archive, digest, count = build(root, args.output, compact=args.compact, from_commit=args.from_commit)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError, zipfile.BadZipFile) as exc:
        parser.exit(1, f"Foliorill: {exc}\n")
    print(f"{count} files: {archive}\nSHA-256: {digest}")


if __name__ == "__main__":
    main()
