"""Durable local storage."""
import os
import sqlite3
from pathlib import Path

def data_root() -> Path:
    p = Path(os.environ.get("FOLIORILL_DATA") or (Path(__file__).resolve().parents[1] / "data")).expanduser().resolve()
    p.mkdir(mode=0o700, parents=True, exist_ok=True)
    return p

def connection() -> sqlite3.Connection:
    c = sqlite3.connect(data_root() / "foliorill.sqlite3", timeout=8)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA secure_delete=ON")
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA busy_timeout=8000")
    return c

def init():
    c = connection()
    try:
        c.execute("PRAGMA journal_mode=WAL")
    finally:
        c.close()
