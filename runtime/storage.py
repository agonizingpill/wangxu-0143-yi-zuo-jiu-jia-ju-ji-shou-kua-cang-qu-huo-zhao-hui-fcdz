"""Open the small SQLite store and apply local migrations atomically."""
from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3
import threading

from runtime.errors import BusinessError

BASE = Path(__file__).resolve().parents[1]
DOMAIN = BASE / "domain"

_INIT_LOCK = threading.Lock()
_INITIALIZED_DATABASES: set[str] = set()
_STATEMENT_CACHE: dict[Path, list[str]] = {}


def location():
    return Path(os.environ.get("SERVICE_DATABASE", "./data/service.sqlite3"))


def statements(path):
    cached = _STATEMENT_CACHE.get(path)
    if cached is not None:
        return cached
    buffer = []
    parsed = []
    for line in path.read_text(encoding="utf-8").splitlines(keepends=True):
        buffer.append(line)
        value = "".join(buffer)
        if sqlite3.complete_statement(value):
            parsed.append(value.strip())
            buffer.clear()
    if any(line.strip() and not line.lstrip().startswith("--") for line in buffer):
        raise RuntimeError(f"Incomplete SQL in {path.name}")
    _STATEMENT_CACHE[path] = parsed
    return parsed


def _database_key(conn):
    row = conn.execute("PRAGMA database_list").fetchone()
    return row[2] if row is not None else ""


def _mark_initialized(conn):
    key = _database_key(conn)
    if key:
        _INITIALIZED_DATABASES.add(key)


def initialize(conn):
    migrations = sorted((DOMAIN / "migrations").glob("*.sql"))
    migration_keys = [f"schema:{path.name}" for path in migrations]
    known = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='service_metadata'"
    ).fetchone()
    if known:
        applied = {row[0] for row in conn.execute("SELECT name FROM service_metadata")}
        if all(key in applied for key in migration_keys):
            _mark_initialized(conn)
            return
    database_key = _database_key(conn)
    if database_key in _INITIALIZED_DATABASES:
        return
    with _INIT_LOCK:
        if database_key in _INITIALIZED_DATABASES:
            return
        conn.execute("BEGIN IMMEDIATE")
        try:
            schema = DOMAIN / "schema.sql"
            for sql in statements(BASE / "runtime" / "schema.sql"):
                conn.execute(sql)
            for key, path in [("schema:domain", schema),
                              *((f"schema:{p.name}", p) for p in migrations)]:
                if not path.is_file() or conn.execute(
                    "SELECT 1 FROM service_metadata WHERE name=?", (key,),
                ).fetchone():
                    continue
                for sql in statements(path):
                    conn.execute(sql)
                conn.execute("INSERT INTO service_metadata VALUES (?, 'applied')", (key,))
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
    _mark_initialized(conn)


def connect(path=None, *, check_same_thread=True):
    path = Path(path) if path is not None else location()
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=8, check_same_thread=check_same_thread)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA busy_timeout=8000")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA journal_mode=WAL")
        initialize(conn)
    except BaseException:
        conn.close()
        raise
    return conn


class _ConnectionPool:
    """Reuse one serialized SQLite connection per database for hot read paths."""

    def __init__(self):
        self._guards: dict[str, dict[str, object]] = {}
        self._locks: dict[str, threading.Lock] = {}
        self._registry = threading.Lock()

    def _key(self, path) -> str:
        return str(Path(path).resolve())

    def lease(self, path):
        key = self._key(path if path is not None else location())
        with self._registry:
            guard = self._guards.get(key)
            lock = self._locks.get(key)
            if guard is None:
                guard = {"conn": None}
                lock = threading.Lock()
                self._guards[key] = guard
                self._locks[key] = lock
        assert lock is not None
        lock.acquire()
        conn = guard["conn"]
        if conn is None:
            conn = connect(path if path is not None else location(),
                           check_same_thread=False)
            guard["conn"] = conn
        return conn, guard, lock


POOL = _ConnectionPool()


@contextmanager
def transaction(path=None, *, write=True, pooled=False):
    if pooled:
        conn, guard, lock = POOL.lease(path)
        try:
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield conn
            conn.commit()
        except sqlite3.IntegrityError as error:
            conn.rollback()
            raise BusinessError("This record conflicts with persistent constraints", code="constraint") from error
        except sqlite3.Error:
            conn.rollback()
            guard["conn"] = None
            try:
                conn.close()
            except sqlite3.Error:
                pass
            raise
        except BaseException:
            conn.rollback()
            raise
        finally:
            lock.release()
        return

    conn = connect(path)
    try:
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield conn
        conn.commit()
    except sqlite3.IntegrityError as error:
        conn.rollback()
        raise BusinessError("This record conflicts with persistent constraints", code="constraint") from error
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()
