"""Workbench side of the prepared-tail-card business.

A preparation is accepted locally first: from that moment the two reserved
original cards stop ordinary first claims, even while the screen machine
installation reply is still unverified. Success is only reported once the
screen machine has persisted the preparation. Swaps are adjudicated by the
screen machine; the workbench continues accepted requests with the same
parameters after lost replies or restarts, answers 202 while an outcome is
unverified, and verifies delivered cards back one pull per card at close.

Every stage commits its own database transaction, so no database lock is held
across an HTTP call and partial reconciliation progress survives failures.
"""
from sqlite3 import Connection

from display.status import read_progress
from edition.segments import SubtitleUnit, serialize_unit
from loading import screen_client
from loading.database import read_transaction, write_transaction
from loading.screen_client import ScreenConflict, ScreenNotFound, ScreenUnreachable
from loading.storage import find_session_load, read_loaded_edition
from loading.tail_storage import (
    TailDelivery,
    TailPrep,
    TailSwap,
    find_tail_delivery,
    find_tail_prep,
    find_tail_swap,
    insert_tail_delivery,
    insert_tail_prep,
    insert_tail_swap,
    list_tail_swaps,
    mark_tail_prep_installed,
    update_tail_swap_state,
)


class TailConflict(Exception):
    "A tail-card request the workbench refuses with HTTP 409."

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class TailPending(Exception):
    "An accepted tail-card request whose outcome is still unverified (HTTP 202)."


class UnknownTail(LookupError):
    pass


def _prep_units(connection: Connection, prep: TailPrep) -> tuple[SubtitleUnit, SubtitleUnit]:
    load = find_session_load(connection, prep.session_id)
    edition = read_loaded_edition(connection, load)
    by_id = {unit.unit_id: unit for unit in edition.units}
    return (by_id[prep.first_unit_id], by_id[prep.second_unit_id])


def _install_tail(connection: Connection, prep: TailPrep) -> None:
    base_url = screen_client.screen_base_url()
    if base_url is None:
        raise TailPending()
    with read_transaction(connection):
        units = _prep_units(connection, prep)
    payload = {
        'tail_id': prep.tail_id,
        'session_id': prep.session_id,
        'edition_id': prep.edition_id,
        'load_id': prep.load_id,
        'base_sequence': prep.base_sequence,
        'units': [serialize_unit(unit) for unit in units],
    }
    try:
        screen_client.install_tail(base_url, payload)
    except ScreenUnreachable as error:
        raise TailPending() from error
    except ScreenConflict as error:
        raise TailConflict(error.reason) from error
    with write_transaction(connection):
        mark_tail_prep_installed(connection, prep.session_id)


def prepare_tail(connection: Connection, session_id: str, request_id: str, load_id: int) -> dict:
    with write_transaction(connection):
        prep = find_tail_prep(connection, session_id)
        if prep is not None:
            if prep.request_id != request_id:
                raise TailConflict('tail_already_prepared')
            if prep.load_id != load_id:
                raise TailConflict('request_conflict')
        else:
            progress = read_progress(connection, session_id)
            if progress is None:
                raise TailConflict('not_loaded')
            if progress.load.load_id != load_id:
                raise TailConflict('load_mismatch')
            if progress.load.unit_count - progress.next_index != 2:
                raise TailConflict('tail_not_due')
            edition = read_loaded_edition(connection, progress.load)
            first, second = edition.units[progress.next_index:]
            prep = TailPrep(
                session_id, request_id, f'tail-{load_id}', load_id, edition.edition_id,
                progress.next_index, first.unit_id, second.unit_id, False,
            )
            insert_tail_prep(connection, prep)

    if not prep.installed:
        _install_tail(connection, prep)

    with read_transaction(connection):
        units = _prep_units(connection, prep)
    return {
        'session_id': session_id,
        'load_id': prep.load_id,
        'edition_id': prep.edition_id,
        'tail_id': prep.tail_id,
        'units': [serialize_unit(unit) for unit in units],
    }


def swap_tail_order(connection: Connection, session_id: str, request_id: str, tail_id: str) -> dict:
    with write_transaction(connection):
        prep = find_tail_prep(connection, session_id)
        if prep is None or prep.tail_id != tail_id:
            raise UnknownTail(tail_id)
        swap = find_tail_swap(connection, session_id, request_id)
        if swap is not None:
            if swap.tail_id != tail_id:
                raise TailConflict('request_conflict')
        else:
            for other in list_tail_swaps(connection, session_id):
                if other.state == 'installed':
                    raise TailConflict('tail_already_swapped')
                if other.state == 'pending':
                    raise TailConflict('tail_swap_pending')
            swap = TailSwap(session_id, request_id, tail_id, 'pending')
            insert_tail_swap(connection, swap)

    if swap.state == 'installed':
        unit_ids = [prep.second_unit_id, prep.first_unit_id]
        return {'tail_id': tail_id, 'request_id': request_id, 'unit_ids': unit_ids}
    if swap.state == 'rejected':
        raise TailConflict('tail_swap_rejected')

    if not prep.installed:
        _install_tail(connection, prep)
    base_url = screen_client.screen_base_url()
    if base_url is None:
        raise TailPending()
    try:
        result = screen_client.swap_tail(base_url, tail_id, request_id)
    except ScreenUnreachable as error:
        raise TailPending() from error
    except ScreenNotFound as error:
        raise TailPending() from error
    except ScreenConflict as error:
        if error.reason == 'tail_swap_rejected':
            with write_transaction(connection):
                update_tail_swap_state(connection, session_id, request_id, 'rejected')
        raise TailConflict(error.reason) from error

    with write_transaction(connection):
        update_tail_swap_state(connection, session_id, request_id, 'installed')
    return {'tail_id': tail_id, 'request_id': request_id, 'unit_ids': list(result['unit_ids'])}


def reconcile_tail_session(connection: Connection, prep: TailPrep) -> None:
    """Pull the screen machine's on-site facts and persist them as verified.

    Each delivered card is verified back by its own pull, so an interrupted
    reconciliation still records the cards already verified; anything left
    unverified raises TailPending and the close answers 202.
    """
    if not prep.installed:
        _install_tail(connection, prep)
    base_url = screen_client.screen_base_url()
    if base_url is None:
        raise TailPending()
    try:
        status = screen_client.tail_status(base_url, prep.tail_id)
    except (ScreenUnreachable, ScreenNotFound) as error:
        raise TailPending() from error

    swap_request_id = status.get('swap_request_id')
    if swap_request_id:
        with write_transaction(connection):
            swap = find_tail_swap(connection, prep.session_id, swap_request_id)
            if swap is not None and swap.state == 'pending':
                update_tail_swap_state(connection, prep.session_id, swap_request_id, 'installed')

    for unit_id in status.get('delivered_unit_ids', []):
        with read_transaction(connection):
            known = find_tail_delivery(connection, prep.session_id, unit_id)
        if known is not None:
            continue
        try:
            delivery = screen_client.tail_delivery(base_url, prep.tail_id, unit_id)
        except (ScreenUnreachable, ScreenNotFound) as error:
            raise TailPending() from error
        with write_transaction(connection):
            insert_tail_delivery(connection, TailDelivery(
                prep.session_id, prep.tail_id, unit_id,
                delivery['request_id'], delivery['actual_sequence'],
            ))
