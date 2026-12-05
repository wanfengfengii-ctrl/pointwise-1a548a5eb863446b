from sqlite3 import Connection, Row

from display.receipts import DeliveryReceipt, make_receipt
from edition.provenance import SourceExcerpt
from edition.segments import SubtitleUnit
from source.timing import TimeWindow


def ensure_display_schema(connection: Connection) -> None:
    connection.execute('''
        CREATE TABLE IF NOT EXISTS display_cursors (
            session_id TEXT PRIMARY KEY NOT NULL REFERENCES session_loads(session_id),
            next_index INTEGER NOT NULL CHECK (next_index >= 0)
        )
    ''')
    connection.execute('''
        CREATE TABLE IF NOT EXISTS delivery_receipts (
            session_id TEXT NOT NULL,
            request_id TEXT NOT NULL,
            load_id INTEGER NOT NULL,
            edition_id INTEGER NOT NULL,
            actual_sequence INTEGER NOT NULL CHECK (actual_sequence > 0),
            unit_id TEXT NOT NULL,
            text TEXT NOT NULL,
            recording_id TEXT NOT NULL,
            revision_id INTEGER NOT NULL REFERENCES source_revisions(revision_id),
            start_ms TEXT NOT NULL,
            end_ms TEXT NOT NULL,
            PRIMARY KEY (session_id, request_id),
            UNIQUE (session_id, actual_sequence),
            UNIQUE (session_id, unit_id),
            FOREIGN KEY (session_id, load_id, edition_id)
                REFERENCES session_loads(session_id, load_id, edition_id),
            FOREIGN KEY (edition_id, unit_id) REFERENCES edition_units(edition_id, unit_id)
        )
    ''')


def read_cursor(connection: Connection, session_id: str) -> int:
    row = connection.execute(
        'SELECT next_index FROM display_cursors WHERE session_id = ?', (session_id,)
    ).fetchone()
    return 0 if row is None else row['next_index']


def advance_cursor(connection: Connection, session_id: str, next_index: int) -> None:
    connection.execute(
        '''INSERT INTO display_cursors (session_id, next_index) VALUES (?, ?)
           ON CONFLICT(session_id) DO UPDATE SET next_index = excluded.next_index''',
        (session_id, next_index),
    )


def insert_receipt(connection: Connection, receipt: DeliveryReceipt) -> None:
    unit = receipt.unit
    excerpt = unit.source
    connection.execute(
        '''INSERT INTO delivery_receipts
           (session_id, request_id, load_id, edition_id, actual_sequence, unit_id,
            text, recording_id, revision_id, start_ms, end_ms)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
        (receipt.session_id, receipt.request_id, receipt.load_id, receipt.edition_id,
         receipt.actual_sequence, unit.unit_id, unit.text, excerpt.recording_id,
         excerpt.revision_id, str(excerpt.window.start_ms), str(excerpt.window.end_ms)),
    )


def _restore_receipt(row: Row) -> DeliveryReceipt:
    window = TimeWindow(int(row['start_ms']), int(row['end_ms']))
    excerpt = SourceExcerpt(row['recording_id'], row['revision_id'], window)
    unit = SubtitleUnit(row['unit_id'], row['text'], excerpt)
    return make_receipt(
        row['session_id'], row['request_id'], row['load_id'], row['edition_id'],
        row['actual_sequence'], unit,
    )


def find_receipt(connection: Connection, session_id: str, request_id: str) -> DeliveryReceipt | None:
    row = connection.execute(
        'SELECT * FROM delivery_receipts WHERE session_id = ? AND request_id = ?',
        (session_id, request_id),
    ).fetchone()
    return None if row is None else _restore_receipt(row)


def list_receipts(connection: Connection, session_id: str) -> tuple[DeliveryReceipt, ...]:
    rows = connection.execute(
        'SELECT * FROM delivery_receipts WHERE session_id = ? ORDER BY actual_sequence',
        (session_id,),
    )
    return tuple(_restore_receipt(row) for row in rows)
