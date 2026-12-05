from dataclasses import dataclass

from edition.segments import DraftUnit, SubtitleUnit, assign_unit_ids, serialize_unit


@dataclass(frozen=True, slots=True)
class ReleasedEdition:
    edition_id: int
    revision_id: int
    units: tuple[SubtitleUnit, ...]


def freeze_edition(edition_id: int, revision_id: int, candidates: list[DraftUnit]) -> ReleasedEdition:
    if not candidates:
        raise ValueError('a fixed edition requires at least one unit')
    if any(candidate.source.revision_id != revision_id for candidate in candidates):
        raise ValueError('all units must come from the selected revision')
    return ReleasedEdition(edition_id, revision_id, assign_unit_ids(edition_id, candidates))


def serialize_edition(edition: ReleasedEdition) -> dict:
    return {
        'edition_id': edition.edition_id,
        'revision_id': edition.revision_id,
        'units': [serialize_unit(unit) for unit in edition.units],
    }
