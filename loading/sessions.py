from sqlite3 import Connection

from edition.storage import find_edition
from loading.database import write_transaction
from loading.manifest import InvalidManifest, parse_manifest
from loading.storage import SessionLoad, find_session_load, insert_session_load
from loading.verification import compare_manifest


class LoadConflict(Exception):
    def __init__(self, reason: str, details: dict | None = None):
        super().__init__(reason)
        self.reason = reason
        self.details = {} if details is None else details


def load_session(
    connection: Connection,
    session_id: str,
    edition_id: int,
    manifest: object,
) -> SessionLoad:
    with write_transaction(connection):
        existing = find_session_load(connection, session_id)
        if existing is not None and existing.edition_id != edition_id:
            raise LoadConflict('session_already_loaded', {'edition_id': existing.edition_id})

        edition = find_edition(connection, edition_id)
        if edition is None:
            raise LoadConflict('unknown_edition')
        try:
            received = parse_manifest(manifest)
        except InvalidManifest as error:
            raise LoadConflict('invalid_manifest', {'message': str(error)}) from error

        check = compare_manifest(edition, received)
        if not check.matches:
            raise LoadConflict('manifest_mismatch', check.details())
        if existing is not None:
            return existing
        return insert_session_load(connection, session_id, edition)
