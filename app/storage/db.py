from __future__ import annotations

import os
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool


def _require_db_url() -> str:
    db_url = os.getenv("RADAR_DOCENT_DB_URL", "").strip()
    if not db_url:
        raise RuntimeError("RADAR_DOCENT_DB_URL is not configured")
    return db_url


_pool: ConnectionPool | None = None
_write_fence = ContextVar('selective_write_fence', default=None)
_transaction_authorization = ContextVar('selective_transaction_authorization', default=None)
_connection_verifier = ContextVar('selective_connection_verifier', default=None)
_trial_conninfo = ContextVar('pipeline_trial_conninfo', default=None)


def in_trial_scope() -> bool:
    return _trial_conninfo.get() is not None


@contextmanager
def trial_connections(conninfo, identity):
    """Use one explicit trial DSN and verify every newly opened store connection."""
    from psycopg.conninfo import conninfo_to_dict
    if any(key.startswith('PG') for key in os.environ):
        raise ValueError('libpq_environment_must_be_empty')
    params = conninfo_to_dict(conninfo)
    if (params.get('host') != identity.socket or params.get('port') != str(identity.port)
            or params.get('dbname') != identity.database or params.get('user') != identity.role
            or any(params.get(key) for key in ('service', 'hostaddr', 'options'))):
        raise ValueError('trial_conninfo_mismatch')
    token = _trial_conninfo.set(conninfo)
    try:
        with verified_connections(identity.verify):
            yield
    finally:
        _trial_conninfo.reset(token)


@contextmanager
def verified_connections(verifier):
    """Verify each newly opened store connection before handing it to a caller."""
    if not callable(verifier):
        raise ValueError('connection_verifier_required')
    if _trial_conninfo.get() is not None and _connection_verifier.get() is not None:
        raise RuntimeError('trial_verifier_override_forbidden')
    token = _connection_verifier.set(verifier)
    try:
        yield
    finally:
        _connection_verifier.reset(token)


@contextmanager
def selective_transaction_fence(fence, authorization=None):
    """Guard selected synchronous DB operations without changing legacy calls."""
    if fence is None:
        raise ValueError('fence_required')
    token = _write_fence.set(fence)
    authority_token = _transaction_authorization.set(authorization)
    try:
        yield
    finally:
        _transaction_authorization.reset(authority_token)
        _write_fence.reset(token)


def get_pool() -> ConnectionPool:
    if _connection_verifier.get() is not None:
        raise RuntimeError('pool_forbidden_in_verified_scope')
    global _pool
    if _pool is None:
        _pool = ConnectionPool(
            conninfo=_require_db_url(),
            min_size=1,
            max_size=10,
            kwargs={
                "autocommit": False,
                "row_factory": dict_row,
            },
            open=True,
        )
    return _pool


def close_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


def _open_connection() -> psycopg.Connection:
    if _trial_conninfo.get() is not None and _connection_verifier.get() is None:
        raise RuntimeError('trial_connection_verifier_required')
    conn = psycopg.connect(
        _trial_conninfo.get() or _require_db_url(),
        autocommit=False,
        row_factory=dict_row,
    )
    verifier = _connection_verifier.get()
    if verifier is not None:
        try:
            verifier(conn)
        except BaseException:
            conn.close()
            raise
    return conn


def get_raw_connection() -> psycopg.Connection:
    if _transaction_authorization.get() is not None or _trial_conninfo.get() is not None:
        raise RuntimeError('raw_connection_forbidden_in_selective_scope')
    return _open_connection()


class PgCompatRow(dict):
    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


class PgCompatCursor:
    def __init__(self, cursor) -> None:
        self._cursor = cursor

    def fetchone(self):
        row = self._cursor.fetchone()
        if row is None:
            return None
        return PgCompatRow(row)

    def fetchall(self):
        return [PgCompatRow(row) for row in self._cursor.fetchall()]

    @property
    def rowcount(self) -> int:
        return self._cursor.rowcount


class PgCompatConnection:
    def __init__(self, conn) -> None:
        self._conn = conn
        self._held_authorization = None

    def _guard(self):
        try:
            fence = _write_fence.get()
            if fence is not None:
                fence.check()
            authorization = _transaction_authorization.get()
            if self._held_authorization is not None and authorization != self._held_authorization:
                raise RuntimeError('transaction_authorization_scope_changed')
            if authorization is not None and self._held_authorization is None:
                authorization.acquire(self._conn)
                self._held_authorization = authorization
        except BaseException:
            self._conn.rollback()
            self._held_authorization = None
            raise

    def execute(self, sql: str, params=None) -> PgCompatCursor:
        self._guard()
        sql_pg = sql.replace("?", "%s")
        cur = self._conn.cursor()
        cur.execute(sql_pg, params or [])
        return PgCompatCursor(cur)

    def close(self) -> None:
        self._conn.close()

    def commit(self) -> None:
        self._guard()
        try:
            self._conn.commit()
        finally:
            self._held_authorization = None

    def rollback(self) -> None:
        try:
            self._conn.rollback()
        finally:
            self._held_authorization = None


def get_connection() -> PgCompatConnection:
    return PgCompatConnection(_open_connection())


def init_db(schema_path: str | None = None) -> str:
    schema_file = Path(schema_path or "app/storage/schema.sql")
    schema_sql = schema_file.read_text(encoding="utf-8")

    with get_raw_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(schema_sql)
        connection.commit()

    return _require_db_url()
