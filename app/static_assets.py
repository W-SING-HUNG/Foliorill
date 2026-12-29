"""Validate public presentation assets by content, independent of ZIP timestamps."""
from functools import lru_cache
import hashlib
import os
from pathlib import Path

from starlette.datastructures import Headers
from starlette.responses import FileResponse, Response
from starlette.staticfiles import StaticFiles


@lru_cache(maxsize=256)
def _content_tag(path, identity):
    # A deployment replacing bytes atomically changes the identity, even if its
    # extracted file length and modification time match the previous release.
    with open(path, "rb") as stream:
        return '"' + hashlib.file_digest(stream, "sha256").hexdigest() + '"'


class PublicAssets(StaticFiles):
    """Only static, non-HTML assets participate in validated reuse."""

    def file_response(self, full_path, stat_result, scope, status_code=200):
        path = Path(full_path)
        if path.suffix.lower() == ".html":
            return FileResponse(full_path, status_code=status_code, stat_result=stat_result,
                                headers={"Cache-Control": "no-store"})
        info: os.stat_result = stat_result
        tag = _content_tag(str(path), (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns))
        headers = {"Cache-Control": "no-cache", "ETag": tag}
        condition = Headers(scope=scope).get("if-none-match", "").strip()
        if condition == "*" or tag in (part.strip().removeprefix("W/") for part in condition.split(",")):
            return Response(status_code=304, headers=headers)
        return FileResponse(full_path, status_code=status_code, stat_result=stat_result, headers=headers)
