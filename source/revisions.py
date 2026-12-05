from dataclasses import dataclass

from source.transcripts import TranscriptSegment, normalize_transcript


@dataclass(frozen=True, slots=True)
class SourceRevision:
    recording_id: str
    duration_ms: int
    segments: tuple[TranscriptSegment, ...]


def build_source_revision(payload: dict) -> SourceRevision:
    recording_id = payload.get('recording_id')
    duration_ms = payload.get('duration_ms')
    if not isinstance(recording_id, str) or not recording_id.strip():
        raise ValueError('recording_id must be a nonblank string')
    if type(duration_ms) is not int or duration_ms <= 0:
        raise ValueError('duration_ms must be a positive integer')

    segments = normalize_transcript(payload.get('segments'), duration_ms)
    return SourceRevision(recording_id, duration_ms, segments)
