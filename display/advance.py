from sqlite3 import Connection

from display.receipts import DeliveryReceipt, make_receipt, same_delivery_parameters
from display.status import read_progress
from display.storage import advance_cursor, find_receipt, insert_receipt
from loading.database import write_transaction
from loading.storage import read_loaded_edition
from loading.tail_storage import find_tail_prep


class DeliveryConflict(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def claim_next(
    connection: Connection,
    session_id: str,
    request_id: str,
    load_id: int,
) -> DeliveryReceipt:
    with write_transaction(connection):
        previous = find_receipt(connection, session_id, request_id)
        if previous is not None:
            if not same_delivery_parameters(previous, load_id):
                raise DeliveryConflict('request_conflict')
            return previous

        progress = read_progress(connection, session_id)
        if progress is None:
            raise DeliveryConflict('not_loaded')
        if progress.load.load_id != load_id:
            raise DeliveryConflict('load_mismatch')
        if progress.exhausted:
            raise DeliveryConflict('exhausted')
        if find_tail_prep(connection, session_id) is not None:
            # Once a preparation is accepted the two remaining original cards
            # belong to the screen machine; earlier receipts still replay above.
            raise DeliveryConflict('tail_reserved')

        edition = read_loaded_edition(connection, progress.load)
        unit = edition.units[progress.next_index]
        actual_sequence = progress.next_index + 1
        receipt = make_receipt(session_id, request_id, load_id, edition.edition_id, actual_sequence, unit)
        advance_cursor(connection, session_id, actual_sequence)
        insert_receipt(connection, receipt)
    return receipt
