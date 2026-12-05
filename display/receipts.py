from dataclasses import dataclass

from edition.segments import SubtitleUnit, serialize_unit


@dataclass(frozen=True, slots=True)
class DeliveryReceipt:
    session_id: str
    request_id: str
    load_id: int
    edition_id: int
    actual_sequence: int
    unit: SubtitleUnit


def make_receipt(
    session_id: str,
    request_id: str,
    load_id: int,
    edition_id: int,
    actual_sequence: int,
    unit: SubtitleUnit,
) -> DeliveryReceipt:
    return DeliveryReceipt(session_id, request_id, load_id, edition_id, actual_sequence, unit)


def same_delivery_parameters(receipt: DeliveryReceipt, load_id: int) -> bool:
    return receipt.load_id == load_id


def serialize_receipt(receipt: DeliveryReceipt) -> dict:
    return {
        'session_id': receipt.session_id,
        'request_id': receipt.request_id,
        'load_id': receipt.load_id,
        'edition_id': receipt.edition_id,
        'actual_sequence': receipt.actual_sequence,
        'unit': serialize_unit(receipt.unit),
    }
