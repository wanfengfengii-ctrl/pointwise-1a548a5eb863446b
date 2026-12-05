from dataclasses import dataclass

from edition.provenance import SourceExcerpt, clip_source_excerpt, serialize_excerpt
from source.revisions import SourceRevision
from source.timing import TimeWindow


@dataclass(frozen=True, slots=True)
class DraftUnit:
    text: str
    source: SourceExcerpt


@dataclass(frozen=True, slots=True)
class SubtitleUnit:
    unit_id: str
    text: str
    source: SourceExcerpt


def collect_cut_units(revision_id: int, revision: SourceRevision, cut: TimeWindow) -> list[DraftUnit]:
    candidates = []
    for segment in revision.segments:
        excerpt = clip_source_excerpt(revision.recording_id, revision_id, segment.window, cut)
        if excerpt is not None:
            candidates.append(DraftUnit(segment.text, excerpt))
    return candidates


def assign_unit_ids(edition_id: int, candidates: list[DraftUnit]) -> tuple[SubtitleUnit, ...]:
    return tuple(
        SubtitleUnit(f'{edition_id}:{ordinal}', candidate.text, candidate.source)
        for ordinal, candidate in enumerate(candidates, start=1)
    )


def serialize_unit(unit: SubtitleUnit) -> dict:
    return {
        'unit_id': unit.unit_id,
        'text': unit.text,
        'source': serialize_excerpt(unit.source),
    }
