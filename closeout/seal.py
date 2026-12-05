from sqlite3 import Connection

from closeout.coverage import inspect_coverage
from closeout.entries import BookEntry, entries_from_receipts
from closeout.storage import BookTail, find_book_by_session, insert_book, insert_book_tail
from loading.database import write_transaction
from loading.storage import find_session_load, read_loaded_edition
from loading.tail_storage import find_tail_prep, list_tail_deliveries, list_tail_swaps
from loading.tails import TailPending, reconcile_tail_session


class CloseoutConflict(Exception):
    def __init__(self, reason: str, missing_unit_ids: tuple[str, ...] = ()):
        super().__init__(reason)
        self.reason = reason
        self.missing_unit_ids = missing_unit_ids


def _seal_tail_session(connection: Connection, session_id: str, request_id: str, load, prep) -> int:
    "Seal a tail-card session once both prepared cards are verified back."
    verified = list_tail_deliveries(connection, session_id)
    if len(verified) < 2:
        raise TailPending()

    coverage = inspect_coverage(connection, load)
    tail_unit_ids = set(prep.unit_ids)
    missing = tuple(unit_id for unit_id in coverage.missing_unit_ids if unit_id not in tail_unit_ids)
    if missing:
        raise CloseoutConflict('incomplete_delivery', missing)

    edition = read_loaded_edition(connection, load)
    units_by_id = {unit.unit_id: unit for unit in edition.units}
    entries = list(entries_from_receipts(coverage.receipts))
    entries.extend(
        BookEntry(delivery.actual_sequence, delivery.request_id, load.edition_id,
                  units_by_id[delivery.unit_id])
        for delivery in verified
    )
    entries.sort(key=lambda entry: entry.actual_sequence)

    book_id = insert_book(connection, load, request_id, tuple(entries))
    adopted_order = tuple(
        delivery.unit_id for delivery in sorted(verified, key=lambda item: item.actual_sequence)
    )
    swaps = list_tail_swaps(connection, session_id)
    installed = [swap for swap in swaps if swap.state == 'installed']
    swap_request_id = installed[0].request_id if installed else None
    insert_book_tail(connection, book_id, BookTail(prep.tail_id, adopted_order, swap_request_id))
    return book_id


def seal_session(connection: Connection, session_id: str, request_id: str) -> int:
    with write_transaction(connection):
        existing = find_book_by_session(connection, session_id)
        if existing is not None:
            return existing.book_id

        load = find_session_load(connection, session_id)
        if load is None:
            raise CloseoutConflict('not_loaded')
        prep = find_tail_prep(connection, session_id)
        if prep is None:
            coverage = inspect_coverage(connection, load)
            if coverage.missing_unit_ids:
                raise CloseoutConflict('incomplete_delivery', coverage.missing_unit_ids)
            entries = entries_from_receipts(coverage.receipts)
            return insert_book(connection, load, request_id, entries)

    # A tail-card session reconciles with the screen machine outside any
    # transaction; each verified card is committed individually on the way.
    reconcile_tail_session(connection, prep)
    with write_transaction(connection):
        existing = find_book_by_session(connection, session_id)
        if existing is not None:
            return existing.book_id
        return _seal_tail_session(connection, session_id, request_id, load, prep)
