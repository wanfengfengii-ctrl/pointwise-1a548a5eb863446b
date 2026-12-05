from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class TimeWindow:
    start_ms: int
    end_ms: int


def parse_time_window(value: object, duration_ms: int | None = None) -> TimeWindow:
    if not isinstance(value, dict):
        raise ValueError('time window must be an object')

    start_ms = value.get('start_ms')
    end_ms = value.get('end_ms')
    if type(start_ms) is not int or type(end_ms) is not int:
        raise ValueError('time endpoints must be integer milliseconds')
    if not 0 <= start_ms < end_ms:
        raise ValueError('time window must satisfy 0 <= start_ms < end_ms')
    if duration_ms is not None and end_ms > duration_ms:
        raise ValueError('time window exceeds recording duration')
    return TimeWindow(start_ms, end_ms)


def intersect_windows(left: TimeWindow, right: TimeWindow) -> TimeWindow | None:
    start_ms = max(left.start_ms, right.start_ms)
    end_ms = min(left.end_ms, right.end_ms)
    if start_ms >= end_ms:
        return None
    return TimeWindow(start_ms, end_ms)
