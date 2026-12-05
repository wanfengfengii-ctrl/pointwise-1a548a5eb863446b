from dataclasses import dataclass
from sqlite3 import Connection

from display.receipts import DeliveryReceipt
from display.storage import list_receipts
from loading.storage import SessionLoad, read_loaded_edition


@dataclass(frozen=True, slots=True)
class CoverageReport:
    missing_unit_ids: tuple[str, ...]
    receipts: tuple[DeliveryReceipt, ...]


def inspect_coverage(connection: Connection, load: SessionLoad) -> CoverageReport:
    edition = read_loaded_edition(connection, load)
    receipts = list_receipts(connection, load.session_id)
    delivered_ids = {receipt.unit.unit_id for receipt in receipts}
    missing = tuple(unit.unit_id for unit in edition.units if unit.unit_id not in delivered_ids)
    return CoverageReport(missing, receipts)
