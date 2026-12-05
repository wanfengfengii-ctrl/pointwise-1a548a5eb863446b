from sqlite3 import Connection

from loading.database import write_transaction
from source.revisions import build_source_revision
from source.storage import insert_source_revision


class InvalidSource(ValueError):
    pass


def register_source(connection: Connection, payload: dict) -> int:
    try:
        revision = build_source_revision(payload)
    except ValueError as error:
        raise InvalidSource(str(error)) from error

    with write_transaction(connection):
        revision_id = insert_source_revision(connection, revision)
    return revision_id
