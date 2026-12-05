from sqlite3 import Connection

from edition.provenance import SourceExcerpt
from edition.releases import ReleasedEdition, freeze_edition
from edition.segments import DraftUnit, SubtitleUnit
from source.timing import TimeWindow


def ensure_edition_schema(connection: Connection) -> None:
    connection.execute('''
        CREATE TABLE IF NOT EXISTS editions (
            edition_id INTEGER PRIMARY KEY,
            revision_id INTEGER NOT NULL REFERENCES source_revisions(revision_id)
        )
    ''')
    connection.execute('''
        CREATE TABLE IF NOT EXISTS edition_units (
            edition_id INTEGER NOT NULL REFERENCES editions(edition_id),
            ordinal INTEGER NOT NULL CHECK (ordinal > 0),
            unit_id TEXT NOT NULL,
            text TEXT NOT NULL,
            start_ms TEXT NOT NULL,
            end_ms TEXT NOT NULL,
            PRIMARY KEY (edition_id, ordinal),
            UNIQUE (edition_id, unit_id)
        )
    ''')


def insert_edition(
    connection: Connection,
    revision_id: int,
    candidates: list[DraftUnit],
) -> ReleasedEdition:
    cursor = connection.execute('INSERT INTO editions (revision_id) VALUES (?)', (revision_id,))
    edition = freeze_edition(cursor.lastrowid, revision_id, candidates)
    connection.executemany(
        '''INSERT INTO edition_units (edition_id, ordinal, unit_id, text, start_ms, end_ms)
           VALUES (?, ?, ?, ?, ?, ?)''',
        ((edition.edition_id, ordinal, unit.unit_id, unit.text,
          str(unit.source.window.start_ms), str(unit.source.window.end_ms))
         for ordinal, unit in enumerate(edition.units, start=1)),
    )
    return edition


def find_edition(connection: Connection, edition_id: int) -> ReleasedEdition | None:
    header = connection.execute(
        '''SELECT e.revision_id, r.recording_id FROM editions AS e
           JOIN source_revisions AS r ON r.revision_id = e.revision_id
           WHERE e.edition_id = ?''',
        (edition_id,),
    ).fetchone()
    if header is None:
        return None

    rows = connection.execute(
        '''SELECT unit_id, text, start_ms, end_ms FROM edition_units
           WHERE edition_id = ? ORDER BY ordinal''',
        (edition_id,),
    )
    units = []
    for row in rows:
        window = TimeWindow(int(row['start_ms']), int(row['end_ms']))
        excerpt = SourceExcerpt(header['recording_id'], header['revision_id'], window)
        units.append(SubtitleUnit(row['unit_id'], row['text'], excerpt))
    return ReleasedEdition(edition_id, header['revision_id'], tuple(units))
