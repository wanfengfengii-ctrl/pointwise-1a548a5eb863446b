from sqlite3 import Connection, Row


def ensure_tail_schema(connection: Connection) -> None:
    connection.execute('''
        CREATE TABLE IF NOT EXISTS tail_preps (
            session_id TEXT PRIMARY KEY REFERENCES session_loads(session_id),
            request_id TEXT NOT NULL,
            tail_id TEXT NOT NULL UNIQUE,
            load_id INTEGER NOT NULL,
            edition_id INTEGER NOT NULL,
            base_sequence INTEGER NOT NULL CHECK (base_sequence >= 0),
            first_unit_id TEXT NOT NULL,
            second_unit_id TEXT NOT NULL,
            installed INTEGER NOT NULL DEFAULT 0 CHECK (installed IN (0, 1)),
            UNIQUE (session_id, request_id)
        )
    ''')
    connection.execute('''
        CREATE TABLE IF NOT EXISTS tail_swaps (
            session_id TEXT NOT NULL,
            request_id TEXT NOT NULL,
            tail_id TEXT NOT NULL,
            state TEXT NOT NULL CHECK (state IN ('pending', 'installed', 'rejected')),
            PRIMARY KEY (session_id, request_id)
        )
    ''')
    connection.execute('''
        CREATE TABLE IF NOT EXISTS tail_deliveries (
            session_id TEXT NOT NULL,
            tail_id TEXT NOT NULL,
            unit_id TEXT NOT NULL,
            request_id TEXT NOT NULL,
            actual_sequence INTEGER NOT NULL CHECK (actual_sequence > 0),
            PRIMARY KEY (session_id, unit_id),
            UNIQUE (session_id, actual_sequence)
        )
    ''')


class TailPrep:
    def __init__(
        self,
        session_id: str,
        request_id: str,
        tail_id: str,
        load_id: int,
        edition_id: int,
        base_sequence: int,
        first_unit_id: str,
        second_unit_id: str,
        installed: bool,
    ):
        self.session_id = session_id
        self.request_id = request_id
        self.tail_id = tail_id
        self.load_id = load_id
        self.edition_id = edition_id
        self.base_sequence = base_sequence
        self.first_unit_id = first_unit_id
        self.second_unit_id = second_unit_id
        self.installed = installed

    @property
    def unit_ids(self) -> tuple[str, str]:
        "The two reserved original cards in preparation-time order."
        return (self.first_unit_id, self.second_unit_id)


class TailSwap:
    def __init__(self, session_id: str, request_id: str, tail_id: str, state: str):
        self.session_id = session_id
        self.request_id = request_id
        self.tail_id = tail_id
        self.state = state


class TailDelivery:
    def __init__(self, session_id: str, tail_id: str, unit_id: str, request_id: str, actual_sequence: int):
        self.session_id = session_id
        self.tail_id = tail_id
        self.unit_id = unit_id
        self.request_id = request_id
        self.actual_sequence = actual_sequence


def _restore_prep(row: Row | None) -> TailPrep | None:
    if row is None:
        return None
    return TailPrep(
        row['session_id'], row['request_id'], row['tail_id'], row['load_id'], row['edition_id'],
        row['base_sequence'], row['first_unit_id'], row['second_unit_id'], bool(row['installed']),
    )


def find_tail_prep(connection: Connection, session_id: str) -> TailPrep | None:
    row = connection.execute(
        'SELECT * FROM tail_preps WHERE session_id = ?', (session_id,)
    ).fetchone()
    return _restore_prep(row)


def insert_tail_prep(connection: Connection, prep: TailPrep) -> None:
    connection.execute(
        '''INSERT INTO tail_preps
           (session_id, request_id, tail_id, load_id, edition_id, base_sequence,
            first_unit_id, second_unit_id, installed)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)''',
        (prep.session_id, prep.request_id, prep.tail_id, prep.load_id, prep.edition_id,
         prep.base_sequence, prep.first_unit_id, prep.second_unit_id, int(prep.installed)),
    )


def mark_tail_prep_installed(connection: Connection, session_id: str) -> None:
    connection.execute(
        'UPDATE tail_preps SET installed = 1 WHERE session_id = ?', (session_id,)
    )


def _restore_swap(row: Row | None) -> TailSwap | None:
    if row is None:
        return None
    return TailSwap(row['session_id'], row['request_id'], row['tail_id'], row['state'])


def find_tail_swap(connection: Connection, session_id: str, request_id: str) -> TailSwap | None:
    row = connection.execute(
        'SELECT * FROM tail_swaps WHERE session_id = ? AND request_id = ?',
        (session_id, request_id),
    ).fetchone()
    return _restore_swap(row)


def list_tail_swaps(connection: Connection, session_id: str) -> tuple[TailSwap, ...]:
    rows = connection.execute(
        'SELECT * FROM tail_swaps WHERE session_id = ? ORDER BY rowid', (session_id,)
    )
    return tuple(_restore_swap(row) for row in rows)


def insert_tail_swap(connection: Connection, swap: TailSwap) -> None:
    connection.execute(
        'INSERT INTO tail_swaps (session_id, request_id, tail_id, state) VALUES (?, ?, ?, ?)',
        (swap.session_id, swap.request_id, swap.tail_id, swap.state),
    )


def update_tail_swap_state(connection: Connection, session_id: str, request_id: str, state: str) -> None:
    connection.execute(
        'UPDATE tail_swaps SET state = ? WHERE session_id = ? AND request_id = ?',
        (state, session_id, request_id),
    )


def _restore_delivery(row: Row | None) -> TailDelivery | None:
    if row is None:
        return None
    return TailDelivery(
        row['session_id'], row['tail_id'], row['unit_id'], row['request_id'], row['actual_sequence'],
    )


def find_tail_delivery(connection: Connection, session_id: str, unit_id: str) -> TailDelivery | None:
    row = connection.execute(
        'SELECT * FROM tail_deliveries WHERE session_id = ? AND unit_id = ?',
        (session_id, unit_id),
    ).fetchone()
    return _restore_delivery(row)


def list_tail_deliveries(connection: Connection, session_id: str) -> tuple[TailDelivery, ...]:
    rows = connection.execute(
        'SELECT * FROM tail_deliveries WHERE session_id = ? ORDER BY actual_sequence',
        (session_id,),
    )
    return tuple(_restore_delivery(row) for row in rows)


def insert_tail_delivery(connection: Connection, delivery: TailDelivery) -> None:
    connection.execute(
        '''INSERT INTO tail_deliveries (session_id, tail_id, unit_id, request_id, actual_sequence)
           VALUES (?, ?, ?, ?, ?)''',
        (delivery.session_id, delivery.tail_id, delivery.unit_id,
         delivery.request_id, delivery.actual_sequence),
    )
