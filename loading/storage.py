from dataclasses import dataclass
from sqlite3 import Connection

from edition.releases import ReleasedEdition
from edition.storage import find_edition


@dataclass(frozen=True, slots=True)
class SessionLoad:
    session_id: str
    load_id: int
    edition_id: int
    unit_count: int


def ensure_loading_schema(connection: Connection) -> None:
    connection.execute('''
        CREATE TABLE IF NOT EXISTS session_loads (
            load_id INTEGER PRIMARY KEY,
            session_id TEXT NOT NULL UNIQUE,
            edition_id INTEGER NOT NULL REFERENCES editions(edition_id),
            unit_count INTEGER NOT NULL CHECK (unit_count > 0),
            UNIQUE (session_id, load_id, edition_id)
        )
    ''')


def insert_session_load(
    connection: Connection,
    session_id: str,
    edition: ReleasedEdition,
) -> SessionLoad:
    unit_count = len(edition.units)
    cursor = connection.execute(
        'INSERT INTO session_loads (session_id, edition_id, unit_count) VALUES (?, ?, ?)',
        (session_id, edition.edition_id, unit_count),
    )
    return SessionLoad(session_id, cursor.lastrowid, edition.edition_id, unit_count)


def find_session_load(connection: Connection, session_id: str) -> SessionLoad | None:
    row = connection.execute(
        'SELECT load_id, edition_id, unit_count FROM session_loads WHERE session_id = ?',
        (session_id,),
    ).fetchone()
    if row is None:
        return None
    return SessionLoad(session_id, row['load_id'], row['edition_id'], row['unit_count'])


def read_loaded_edition(connection: Connection, load: SessionLoad) -> ReleasedEdition:
    edition = find_edition(connection, load.edition_id)
    if edition is None or len(edition.units) != load.unit_count:
        raise RuntimeError('verified session load has no matching fixed edition')
    return edition
