from sqlite3 import Connection

from closeout.coverage import inspect_coverage
from closeout.entries import entries_from_receipts
from closeout.storage import find_book_by_session, insert_book
from loading.database import write_transaction
from loading.storage import find_session_load


class CloseoutConflict(Exception):
    def __init__(self, reason: str, missing_unit_ids: tuple[str, ...] = ()):
        super().__init__(reason)
        self.reason = reason
        self.missing_unit_ids = missing_unit_ids


def seal_session(connection: Connection, session_id: str, request_id: str) -> int:
    with write_transaction(connection):
        existing = find_book_by_session(connection, session_id)
        if existing is not None:
            return existing.book_id

        load = find_session_load(connection, session_id)
        if load is None:
            raise CloseoutConflict('not_loaded')
        coverage = inspect_coverage(connection, load)
        if coverage.missing_unit_ids:
            raise CloseoutConflict('incomplete_delivery', coverage.missing_unit_ids)

        entries = entries_from_receipts(coverage.receipts)
        book_id = insert_book(connection, load, request_id, entries)
    return book_id
