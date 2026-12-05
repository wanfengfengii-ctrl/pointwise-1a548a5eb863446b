from dataclasses import dataclass
from sqlite3 import Connection, Row

from closeout.entries import BookEntry
from edition.provenance import SourceExcerpt
from edition.segments import SubtitleUnit
from loading.storage import SessionLoad
from source.timing import TimeWindow


@dataclass(frozen=True, slots=True)
class ClosedBook:
    book_id: int
    session_id: str
    load_id: int
    edition_id: int
    close_request_id: str
    entries: tuple[BookEntry, ...]


def ensure_closeout_schema(connection: Connection) -> None:
    connection.execute('''
        CREATE TABLE IF NOT EXISTS closed_books (
            book_id INTEGER PRIMARY KEY,
            session_id TEXT NOT NULL UNIQUE,
            load_id INTEGER NOT NULL,
            edition_id INTEGER NOT NULL,
            close_request_id TEXT NOT NULL,
            FOREIGN KEY (session_id, load_id, edition_id)
                REFERENCES session_loads(session_id, load_id, edition_id)
        )
    ''')
    connection.execute('''
        CREATE TABLE IF NOT EXISTS book_entries (
            book_id INTEGER NOT NULL REFERENCES closed_books(book_id),
            actual_sequence INTEGER NOT NULL CHECK (actual_sequence > 0),
            request_id TEXT NOT NULL,
            unit_id TEXT NOT NULL,
            text TEXT NOT NULL,
            recording_id TEXT NOT NULL,
            revision_id INTEGER NOT NULL REFERENCES source_revisions(revision_id),
            start_ms TEXT NOT NULL,
            end_ms TEXT NOT NULL,
            PRIMARY KEY (book_id, actual_sequence),
            UNIQUE (book_id, request_id),
            UNIQUE (book_id, unit_id)
        )
    ''')


def insert_book(
    connection: Connection,
    load: SessionLoad,
    request_id: str,
    entries: tuple[BookEntry, ...],
) -> int:
    cursor = connection.execute(
        '''INSERT INTO closed_books (session_id, load_id, edition_id, close_request_id)
           VALUES (?, ?, ?, ?)''',
        (load.session_id, load.load_id, load.edition_id, request_id),
    )
    book_id = cursor.lastrowid
    connection.executemany(
        '''INSERT INTO book_entries (book_id, actual_sequence, request_id, unit_id, text,
                                    recording_id, revision_id, start_ms, end_ms)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)''',
        ((book_id, entry.actual_sequence, entry.request_id, entry.unit.unit_id, entry.unit.text,
          entry.unit.source.recording_id, entry.unit.source.revision_id,
          str(entry.unit.source.window.start_ms), str(entry.unit.source.window.end_ms))
         for entry in entries),
    )
    return book_id


def _restore_book(connection: Connection, header: Row | None) -> ClosedBook | None:
    if header is None:
        return None
    rows = connection.execute(
        'SELECT * FROM book_entries WHERE book_id = ? ORDER BY actual_sequence',
        (header['book_id'],),
    )
    entries = []
    for row in rows:
        window = TimeWindow(int(row['start_ms']), int(row['end_ms']))
        excerpt = SourceExcerpt(row['recording_id'], row['revision_id'], window)
        unit = SubtitleUnit(row['unit_id'], row['text'], excerpt)
        entries.append(BookEntry(row['actual_sequence'], row['request_id'], header['edition_id'], unit))
    return ClosedBook(
        header['book_id'], header['session_id'], header['load_id'], header['edition_id'],
        header['close_request_id'], tuple(entries),
    )


def find_book_by_session(connection: Connection, session_id: str) -> ClosedBook | None:
    header = connection.execute('SELECT * FROM closed_books WHERE session_id = ?', (session_id,)).fetchone()
    return _restore_book(connection, header)


def find_book(connection: Connection, book_id: int) -> ClosedBook | None:
    header = connection.execute('SELECT * FROM closed_books WHERE book_id = ?', (book_id,)).fetchone()
    return _restore_book(connection, header)
