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


def _version(root: Path) -> str:
    version = json.loads((root / "package.json").read_text(encoding="utf-8"))["version"]
    if not isinstance(version, str) or not re.fullmatch(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)", version):
        raise ValueError("Expected a three-part release version in package.json")
    return version


def sources(root: Path) -> list[str]:
    manifest = root / MANIFEST
    if manifest.is_symlink() or manifest.parent.is_symlink():
        raise ValueError("The source manifest must be a regular project file")
    lines = manifest.read_text(encoding="utf-8").splitlines()
    if not lines or lines != sorted(set(lines)) or not {MANIFEST, "package.json"}.issubset(lines):
        raise ValueError("Source manifest must be complete, sorted and unique")
    if len({name.casefold() for name in lines}) != len(lines):
        raise ValueError("Source names must be distinct on case-insensitive filesystems")
    for name in lines:
        parts = PurePosixPath(name).parts
        if (not parts or PurePosixPath(name).is_absolute() or name != "/".join(parts) or
                any(p in {".", ".."} or not re.fullmatch(r"[A-Za-z0-9._-]+", p) for p in parts)):
            raise ValueError(f"Invalid manifest path: {name}")
        path = root
        for part in parts:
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


def build(root: Path, dest: Path, *, compact: bool = False):
    root = root.resolve()
    dest = dest.resolve()
    if dest.is_relative_to(root):
        raise ValueError("Choose an output directory outside the source tree")
    names = sources(root)
    version = _version(root)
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
                payload = (root / name).read_bytes()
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
    parser.add_argument("--check-tracked", action="store_true", help="Require the manifest to match the Git index")
    parser.add_argument("output", type=Path, help="New release files are created in this directory")
    args = parser.parse_args()
    try:
        root = Path(__file__).resolve().parents[1]
        if args.check_tracked:
            check_tracked(root)
        archive, digest, count = build(root, args.output, compact=args.compact)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError, zipfile.BadZipFile) as exc:
        parser.exit(1, f"Foliorill: {exc}\n")
    print(f"{count} files: {archive}\nSHA-256: {digest}")


if __name__ == "__main__":
    main()
