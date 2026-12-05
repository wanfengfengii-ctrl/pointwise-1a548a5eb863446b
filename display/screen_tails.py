from sqlite3 import Connection

from display.screen_storage import (
    ScreenDelivery,
    ScreenTail,
    find_delivery_by_request,
    find_delivery_by_unit,
    find_screen_tail,
    find_swap_request,
    insert_screen_delivery,
    insert_screen_tail,
    insert_swap_request,
    list_screen_deliveries,
    mark_tail_swapped,
)
from edition.segments import SubtitleUnit
from loading.database import write_transaction


class ScreenConflict(Exception):
    "A tail-card request that the screen machine refuses with HTTP 409."

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class UnknownTail(LookupError):
    pass


class UnknownScreenReceipt(LookupError):
    pass


class UnknownScreenDelivery(LookupError):
    pass


def _require_tail(connection: Connection, tail_id: str) -> ScreenTail:
    tail = find_screen_tail(connection, tail_id)
    if tail is None:
        raise UnknownTail(tail_id)
    return tail


def install_tail(
    connection: Connection,
    *,
    tail_id: str,
    session_id: str,
    edition_id: int,
    load_id: int,
    base_sequence: int,
    units: tuple[SubtitleUnit, SubtitleUnit],
) -> ScreenTail:
    "Persist a prepared tail pair; replays of the same installation return the stored tail."
    with write_transaction(connection):
        existing = find_screen_tail(connection, tail_id)
        if existing is not None:
            same = (
                existing.session_id == session_id
                and existing.edition_id == edition_id
                and existing.load_id == load_id
                and existing.base_sequence == base_sequence
                and existing.units == tuple(units)
            )
            if not same:
                raise ScreenConflict('request_conflict')
            return existing
        tail = insert_screen_tail(
            connection, tail_id, session_id, edition_id, load_id, base_sequence, tuple(units),
        )
    return tail


def swap_tail(connection: Connection, tail_id: str, request_id: str) -> tuple[str, ...]:
    """Decide a swap on the screen machine.

    The screen machine adjudicates: while no tail card has been delivered it
    installs the reversed order atomically and reports the new order; once the
    old order's first card is delivered the swap is rejected. Both outcomes are
    persisted so a lost reply can be retried with the same request_id.
    """
    with write_transaction(connection):
        tail = _require_tail(connection, tail_id)
        prior = find_swap_request(connection, tail_id, request_id)
        if prior is not None:
            if prior == 'installed':
                return tuple(unit.unit_id for unit in tail.effective_units)
            raise ScreenConflict('tail_swap_rejected')
        if tail.swapped:
            raise ScreenConflict('tail_already_swapped')
        if list_screen_deliveries(connection, tail_id):
            insert_swap_request(connection, tail_id, request_id, 'rejected')
            raise ScreenConflict('tail_swap_rejected')
        mark_tail_swapped(connection, tail_id, request_id)
        insert_swap_request(connection, tail_id, request_id, 'installed')
        tail = _require_tail(connection, tail_id)
        return tuple(unit.unit_id for unit in tail.effective_units)


def show_tail(connection: Connection, tail_id: str, request_id: str, unit_id: str) -> ScreenDelivery:
    """Actually deliver one tail card, at most once, in the effective order.

    Replays of an accepted request return the stored receipt without delivering
    again; a different unit for an accepted request conflicts. An out-of-order
    request is refused and leaves no first execution behind.
    """
    with write_transaction(connection):
        tail = _require_tail(connection, tail_id)
        previous = find_delivery_by_request(connection, tail_id, request_id)
        if previous is not None:
            if previous.unit_id != unit_id:
                raise ScreenConflict('request_conflict')
            return previous

        known_unit_ids = {unit.unit_id for unit in tail.units}
        if unit_id not in known_unit_ids:
            raise ScreenConflict('unknown_unit')
        delivered = list_screen_deliveries(connection, tail_id)
        if len(delivered) >= len(tail.units):
            raise ScreenConflict('exhausted')
        expected = tail.effective_units[len(delivered)]
        if unit_id != expected.unit_id:
            raise ScreenConflict('out_of_order')

        delivery = ScreenDelivery(
            tail_id, request_id, unit_id, tail.base_sequence + len(delivered) + 1,
        )
        insert_screen_delivery(connection, delivery)
    return delivery


def tail_status(connection: Connection, tail_id: str) -> tuple[ScreenTail, tuple[ScreenDelivery, ...]]:
    tail = _require_tail(connection, tail_id)
    return tail, list_screen_deliveries(connection, tail_id)


def tail_delivery_for_unit(connection: Connection, tail_id: str, unit_id: str) -> ScreenDelivery:
    _require_tail(connection, tail_id)
    delivery = find_delivery_by_unit(connection, tail_id, unit_id)
    if delivery is None:
        raise UnknownScreenDelivery(unit_id)
    return delivery


def tail_receipt(connection: Connection, tail_id: str, request_id: str) -> ScreenDelivery:
    "Look up a delivery first execution; querying never delivers a card."
    _require_tail(connection, tail_id)
    delivery = find_delivery_by_request(connection, tail_id, request_id)
    if delivery is None:
        raise UnknownScreenReceipt(request_id)
    return delivery
