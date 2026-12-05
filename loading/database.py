from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
import sqlite3


MAX_DATABASE_ID = (1 << 63) - 1


def is_database_id(value: object) -> bool:
    return type(value) is int and 1 <= value <= MAX_DATABASE_ID


def open_database(path: str | Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path, timeout=10.0, isolation_level=None)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute('PRAGMA foreign_keys = ON')
    except sqlite3.Error:
        connection.close()
        raise
    return connection


@contextmanager
def _transaction(connection: sqlite3.Connection, begin: str) -> Iterator[sqlite3.Connection]:
    connection.execute(begin)
    try:
        yield connection
        connection.commit()
    except BaseException:
        connection.rollback()
        raise


def read_transaction(connection: sqlite3.Connection):
    return _transaction(connection, 'BEGIN')


def write_transaction(connection: sqlite3.Connection):
    return _transaction(connection, 'BEGIN IMMEDIATE')
