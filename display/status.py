from dataclasses import dataclass
from sqlite3 import Connection

from display.receipts import DeliveryReceipt
from display.storage import find_receipt, read_cursor
from loading.database import read_transaction
from loading.storage import SessionLoad, find_session_load


@dataclass(frozen=True, slots=True)
class DeliveryProgress:
    load: SessionLoad
    next_index: int

    @property
    def exhausted(self) -> bool:
        return self.next_index >= self.load.unit_count


class UnknownReceipt(LookupError):
    pass


def read_progress(connection: Connection, session_id: str) -> DeliveryProgress | None:
    load = find_session_load(connection, session_id)
    if load is None:
        return None
    return DeliveryProgress(load, read_cursor(connection, session_id))


def lookup_receipt(connection: Connection, session_id: str, request_id: str) -> DeliveryReceipt:
    with read_transaction(connection):
        receipt = find_receipt(connection, session_id, request_id)
    if receipt is None:
        raise UnknownReceipt(request_id)
    return receipt
