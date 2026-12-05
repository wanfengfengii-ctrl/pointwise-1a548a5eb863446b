from dataclasses import dataclass

from source.timing import TimeWindow, parse_time_window


@dataclass(frozen=True, slots=True)
class TranscriptSegment:
    window: TimeWindow
    text: str


def normalize_transcript(value: object, duration_ms: int) -> tuple[TranscriptSegment, ...]:
    if not isinstance(value, list):
        raise ValueError('segments must be an array')

    segments = []
    for index, raw_segment in enumerate(value):
        try:
            window = parse_time_window(raw_segment, duration_ms)
            text = raw_segment.get('text')
            if not isinstance(text, str) or not text.strip():
                raise ValueError('transcript text must be a nonblank string')
        except ValueError as error:
            raise ValueError(f'segments[{index}]: {error}') from error
        segments.append(TranscriptSegment(window, text))

    segments.sort(key=lambda segment: segment.window.start_ms)
    for previous, current in zip(segments, segments[1:]):
        if previous.window.end_ms > current.window.start_ms:
            raise ValueError('transcript windows overlap')
    return tuple(segments)
