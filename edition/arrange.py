from sqlite3 import Connection

from edition.releases import ReleasedEdition
from edition.segments import collect_cut_units
from edition.storage import insert_edition
from loading.database import is_database_id, write_transaction
from source.storage import find_source_revision
from source.timing import parse_time_window


class UnknownRevision(LookupError):
    pass


class InvalidEdition(ValueError):
    pass


def issue_edition(connection: Connection, payload: dict) -> ReleasedEdition:
    revision_id = payload.get('revision_id')
    if not is_database_id(revision_id):
        raise InvalidEdition('revision_id must be a positive database identifier')

    with write_transaction(connection):
        revision = find_source_revision(connection, revision_id)
        if revision is None:
            raise UnknownRevision(revision_id)

        cuts = payload.get('cuts')
        if not isinstance(cuts, list):
            raise InvalidEdition('cuts must be an array')

        candidates = []
        for index, raw_cut in enumerate(cuts):
            try:
                cut = parse_time_window(raw_cut, revision.duration_ms)
            except ValueError as error:
                raise InvalidEdition(f'cuts[{index}]: {error}') from error
            candidates.extend(collect_cut_units(revision_id, revision, cut))

        if not candidates:
            raise InvalidEdition('no positive-length transcript intersections')
        edition = insert_edition(connection, revision_id, candidates)
    return edition
