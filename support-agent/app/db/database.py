import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from app.db.models import SCHEMA_SQL

DEFAULT_DB_PATH = "data/support.db"


def get_db_path(db_path: str | Path | None = None) -> Path:
    resolved = db_path or os.getenv("APP_DB_PATH", DEFAULT_DB_PATH)
    return Path(resolved)


@contextmanager
def get_connection(db_path: str | Path | None = None) -> Iterator[sqlite3.Connection]:
    path = get_db_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: str | Path | None = None) -> Path:
    path = get_db_path(db_path)
    with get_connection(path) as conn:
        conn.executescript(SCHEMA_SQL)
    return path