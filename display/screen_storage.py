import json
from sqlite3 import Connection, Row

from edition.provenance import SourceExcerpt
from edition.segments import SubtitleUnit
from source.timing import TimeWindow


def ensure_screen_schema(connection: Connection) -> None:
    connection.execute('''
        CREATE TABLE IF NOT EXISTS screen_tails (
            tail_id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            edition_id INTEGER NOT NULL,
            load_id INTEGER NOT NULL,
            base_sequence INTEGER NOT NULL CHECK (base_sequence >= 0),
            units TEXT NOT NULL,
            swapped INTEGER NOT NULL DEFAULT 0 CHECK (swapped IN (0, 1)),
            swap_request_id TEXT
        )
    ''')
    connection.execute('''
        CREATE TABLE IF NOT EXISTS screen_swap_requests (
            tail_id TEXT NOT NULL REFERENCES screen_tails(tail_id),
            request_id TEXT NOT NULL,
            outcome TEXT NOT NULL CHECK (outcome IN ('installed', 'rejected')),
            PRIMARY KEY (tail_id, request_id)
        )
    ''')
    connection.execute('''
        CREATE TABLE IF NOT EXISTS screen_deliveries (
            tail_id TEXT NOT NULL REFERENCES screen_tails(tail_id),
            request_id TEXT NOT NULL,
            unit_id TEXT NOT NULL,
            actual_sequence INTEGER NOT NULL CHECK (actual_sequence > 0),
            PRIMARY KEY (tail_id, request_id),
            UNIQUE (tail_id, unit_id),
            UNIQUE (tail_id, actual_sequence)
        )
    ''')


class ScreenTail:
    def __init__(
        self,
        tail_id: str,
        session_id: str,
        edition_id: int,
        load_id: int,
        base_sequence: int,
        units: tuple[SubtitleUnit, SubtitleUnit],
        swapped: bool,
        swap_request_id: str | None,
    ):
        self.tail_id = tail_id
        self.session_id = session_id
        self.edition_id = edition_id
        self.load_id = load_id
        self.base_sequence = base_sequence
        self.units = units
        self.swapped = swapped
        self.swap_request_id = swap_request_id

    @property
    def effective_units(self) -> tuple[SubtitleUnit, SubtitleUnit]:
        "The two tail cards in the order the screen machine currently honors."
        first, second = self.units
        return (second, first) if self.swapped else (first, second)


class ScreenDelivery:
    def __init__(self, tail_id: str, request_id: str, unit_id: str, actual_sequence: int):
        self.tail_id = tail_id
        self.request_id = request_id
        self.unit_id = unit_id
        self.actual_sequence = actual_sequence


def _unit_to_json(unit: SubtitleUnit) -> dict:
    return {
        'unit_id': unit.unit_id,
        'text': unit.text,
        'source': {
            'recording_id': unit.source.recording_id,
            'revision_id': unit.source.revision_id,
            'start_ms': unit.source.window.start_ms,
            'end_ms': unit.source.window.end_ms,
        },
    }


def _unit_from_json(value: dict) -> SubtitleUnit:
    source = value['source']
    window = TimeWindow(int(source['start_ms']), int(source['end_ms']))
    excerpt = SourceExcerpt(source['recording_id'], int(source['revision_id']), window)
    return SubtitleUnit(value['unit_id'], value['text'], excerpt)


def serialize_screen_unit(unit: SubtitleUnit) -> dict:
    return _unit_to_json(unit)


def insert_screen_tail(
    connection: Connection,
    tail_id: str,
    session_id: str,
    edition_id: int,
    load_id: int,
    base_sequence: int,
    units: tuple[SubtitleUnit, SubtitleUnit],
) -> ScreenTail:
    payload = json.dumps([_unit_to_json(unit) for unit in units], ensure_ascii=False)
    connection.execute(
        '''INSERT INTO screen_tails
           (tail_id, session_id, edition_id, load_id, base_sequence, units, swapped, swap_request_id)
           VALUES (?, ?, ?, ?, ?, ?, 0, NULL)''',
        (tail_id, session_id, edition_id, load_id, base_sequence, payload),
    )
    return ScreenTail(tail_id, session_id, edition_id, load_id, base_sequence, units, False, None)


def _restore_tail(row: Row | None) -> ScreenTail | None:
    if row is None:
        return None
    units = tuple(_unit_from_json(item) for item in json.loads(row['units']))
    return ScreenTail(
        row['tail_id'], row['session_id'], row['edition_id'], row['load_id'],
        row['base_sequence'], units, bool(row['swapped']), row['swap_request_id'],
    )


def find_screen_tail(connection: Connection, tail_id: str) -> ScreenTail | None:
    row = connection.execute('SELECT * FROM screen_tails WHERE tail_id = ?', (tail_id,)).fetchone()
    return _restore_tail(row)


def mark_tail_swapped(connection: Connection, tail_id: str, swap_request_id: str) -> None:
    connection.execute(
        'UPDATE screen_tails SET swapped = 1, swap_request_id = ? WHERE tail_id = ?',
        (swap_request_id, tail_id),
    )


def insert_swap_request(connection: Connection, tail_id: str, request_id: str, outcome: str) -> None:
    connection.execute(
        'INSERT INTO screen_swap_requests (tail_id, request_id, outcome) VALUES (?, ?, ?)',
        (tail_id, request_id, outcome),
    )


def find_swap_request(connection: Connection, tail_id: str, request_id: str) -> str | None:
    row = connection.execute(
        'SELECT outcome FROM screen_swap_requests WHERE tail_id = ? AND request_id = ?',
        (tail_id, request_id),
    ).fetchone()
    return None if row is None else row['outcome']


def insert_screen_delivery(connection: Connection, delivery: ScreenDelivery) -> None:
    connection.execute(
        '''INSERT INTO screen_deliveries (tail_id, request_id, unit_id, actual_sequence)
           VALUES (?, ?, ?, ?)''',
        (delivery.tail_id, delivery.request_id, delivery.unit_id, delivery.actual_sequence),
    )


def _restore_delivery(row: Row | None) -> ScreenDelivery | None:
    if row is None:
        return None
    return ScreenDelivery(row['tail_id'], row['request_id'], row['unit_id'], row['actual_sequence'])


def find_delivery_by_request(connection: Connection, tail_id: str, request_id: str) -> ScreenDelivery | None:
    row = connection.execute(
        'SELECT * FROM screen_deliveries WHERE tail_id = ? AND request_id = ?',
        (tail_id, request_id),
    ).fetchone()
    return _restore_delivery(row)


def find_delivery_by_unit(connection: Connection, tail_id: str, unit_id: str) -> ScreenDelivery | None:
    row = connection.execute(
        'SELECT * FROM screen_deliveries WHERE tail_id = ? AND unit_id = ?',
        (tail_id, unit_id),
    ).fetchone()
    return _restore_delivery(row)


def list_screen_deliveries(connection: Connection, tail_id: str) -> tuple[ScreenDelivery, ...]:
    rows = connection.execute(
        'SELECT * FROM screen_deliveries WHERE tail_id = ? ORDER BY actual_sequence',
        (tail_id,),
    )
    return tuple(_restore_delivery(row) for row in rows)
