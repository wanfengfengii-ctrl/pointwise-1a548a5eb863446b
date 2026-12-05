from dataclasses import dataclass

from display.receipts import DeliveryReceipt
from edition.segments import SubtitleUnit, serialize_unit


@dataclass(frozen=True, slots=True)
class BookEntry:
    actual_sequence: int
    request_id: str
    edition_id: int
    unit: SubtitleUnit


def entries_from_receipts(receipts: tuple[DeliveryReceipt, ...]) -> tuple[BookEntry, ...]:
    ordered = sorted(receipts, key=lambda receipt: receipt.actual_sequence)
    return tuple(
        BookEntry(receipt.actual_sequence, receipt.request_id, receipt.edition_id, receipt.unit)
        for receipt in ordered
    )


def serialize_book_entry(entry: BookEntry) -> dict:
    return {
        'actual_sequence': entry.actual_sequence,
        'request_id': entry.request_id,
        'edition_id': entry.edition_id,
        'unit': serialize_unit(entry.unit),
    }
