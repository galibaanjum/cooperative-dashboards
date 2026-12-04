"""SQLite connection helpers and schema migrations.

Queries use '?' placeholders and standard SQL so the move to Postgres only touches connect() and the one
json_group_array query in directory.py.
"""
import datetime
import json
import sqlite3
import uuid
from pathlib import Path

from .config import PACKAGE, settings


def now():
    """The current UTC time as an ISO string with microseconds. Timestamps compare correctly as strings."""
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="microseconds")


def new_id():
    """A new random id for any row."""
    return str(uuid.uuid4())


def connect(write=False, db=None):
    """Open the database, read-only unless write=True. RuntimeError if it hasn't been created yet."""
    path = Path(db or settings().db)
    if not path.exists():
        raise RuntimeError(f"No database at {path}. Run: python -m nursery init")
    con = sqlite3.connect(f"file:{path}?mode={'rw' if write else 'ro'}", uri=True, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("pragma foreign_keys=on")
    return con


def q(con, sql, *args):
    """Run a query and return the rows as dicts."""
    return [dict(r) for r in con.execute(sql, args).fetchall()]


def one(con, sql, *args):
    """The first row of a query as a dict, or None."""
    rows = q(con, sql, *args)
    return rows[0] if rows else None


def dumps(value):
    """Encode a value for a JSON column. Keys are sorted so equal values are equal as text."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def loads(value):
    """Decode a JSON column, passing through values that are already decoded or empty."""
    return json.loads(value) if isinstance(value, str) and value else value


def backup(dest, db=None):
    """Copy the database to dest using SQLite's backup API, which is consistent even while the app is writing."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with connect(db=db) as src, sqlite3.connect(dest) as out:
        src.backup(out)
    out.close()
    return dest


def restore(src, db=None):
    """Replace the database's contents with a backup file. Stop the app first."""
    src = Path(src)
    if not src.is_file():
        raise RuntimeError(f"no backup at {src}")
    with sqlite3.connect(f"file:{src}?mode=ro", uri=True) as backup_con:
        if not backup_con.execute("select 1 from sqlite_master where name='alembic_version'").fetchone():
            raise RuntimeError(f"{src} isn't a dashboard database")
        with sqlite3.connect(Path(db or settings().db)) as live:
            backup_con.backup(live)
        live.close()
    backup_con.close()


def migrate(db=None):
    """Upgrade the database to the latest schema, creating the file if needed."""
    from alembic import command
    from alembic.config import Config
    path = Path(db or settings().db)
    path.parent.mkdir(parents=True, exist_ok=True)
    cfg = Config()
    cfg.set_main_option("script_location", str(PACKAGE / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{path}")
    command.upgrade(cfg, "head")


def schema_version(db=None):
    """The Alembic revision the database is at."""
    with connect(db=db) as con:
        row = one(con, "select version_num from alembic_version")
    return row and row["version_num"]
