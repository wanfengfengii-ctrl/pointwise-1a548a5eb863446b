from dataclasses import dataclass

from edition.provenance import SourceExcerpt, parse_excerpt


class InvalidManifest(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ReceivedUnit:
    unit_id: str
    text: str
    source: SourceExcerpt


def parse_manifest(value: object) -> tuple[ReceivedUnit, ...]:
    if not isinstance(value, list):
        raise InvalidManifest('units must be an array')

    received = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise InvalidManifest(f'units[{index}] must be an object')
        unit_id = item.get('unit_id')
        text = item.get('text')
        if not isinstance(unit_id, str) or not unit_id.strip():
            raise InvalidManifest(f'units[{index}].unit_id must be a nonblank string')
        if not isinstance(text, str):
            raise InvalidManifest(f'units[{index}].text must be a string')
        try:
            source = parse_excerpt(item.get('source'))
        except ValueError as error:
            raise InvalidManifest(f'units[{index}].source: {error}') from error
        received.append(ReceivedUnit(unit_id, text, source))
    return tuple(received)
