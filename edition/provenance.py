from dataclasses import dataclass

from source.timing import TimeWindow, intersect_windows, parse_time_window


@dataclass(frozen=True, slots=True)
class SourceExcerpt:
    recording_id: str
    revision_id: int
    window: TimeWindow


def clip_source_excerpt(
    recording_id: str,
    revision_id: int,
    transcript_window: TimeWindow,
    cut: TimeWindow,
) -> SourceExcerpt | None:
    intersection = intersect_windows(transcript_window, cut)
    if intersection is None:
        return None
    return SourceExcerpt(recording_id, revision_id, intersection)


def parse_excerpt(value: object) -> SourceExcerpt:
    window = parse_time_window(value)
    recording_id = value.get('recording_id')
    revision_id = value.get('revision_id')
    if not isinstance(recording_id, str) or not recording_id.strip():
        raise ValueError('source.recording_id must be a nonblank string')
    if type(revision_id) is not int or revision_id < 1:
        raise ValueError('source.revision_id must be a positive integer')
    return SourceExcerpt(recording_id, revision_id, window)


def serialize_excerpt(excerpt: SourceExcerpt) -> dict:
    return {
        'recording_id': excerpt.recording_id,
        'revision_id': excerpt.revision_id,
        'start_ms': excerpt.window.start_ms,
        'end_ms': excerpt.window.end_ms,
    }
