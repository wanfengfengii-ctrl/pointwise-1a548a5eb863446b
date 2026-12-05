from collections import Counter
from dataclasses import dataclass

from edition.releases import ReleasedEdition
from loading.manifest import ReceivedUnit


@dataclass(frozen=True, slots=True)
class ManifestCheck:
    missing_unit_ids: tuple[str, ...]
    unexpected_unit_ids: tuple[str, ...]
    duplicate_unit_ids: tuple[str, ...]
    changed_unit_ids: tuple[str, ...]

    @property
    def matches(self) -> bool:
        return not any((self.missing_unit_ids, self.unexpected_unit_ids,
                        self.duplicate_unit_ids, self.changed_unit_ids))

    def details(self) -> dict:
        return {
            'missing_unit_ids': list(self.missing_unit_ids),
            'unexpected_unit_ids': list(self.unexpected_unit_ids),
            'duplicate_unit_ids': list(self.duplicate_unit_ids),
            'changed_unit_ids': list(self.changed_unit_ids),
        }


def compare_manifest(edition: ReleasedEdition, received: tuple[ReceivedUnit, ...]) -> ManifestCheck:
    expected = {unit.unit_id: unit for unit in edition.units}
    counts = Counter(unit.unit_id for unit in received)
    changed = set()
    for received_unit in received:
        expected_unit = expected.get(received_unit.unit_id)
        if expected_unit is None:
            continue
        if received_unit.text != expected_unit.text or received_unit.source != expected_unit.source:
            changed.add(received_unit.unit_id)

    return ManifestCheck(
        missing_unit_ids=tuple(unit_id for unit_id in expected if unit_id not in counts),
        unexpected_unit_ids=tuple(sorted(counts.keys() - expected.keys())),
        duplicate_unit_ids=tuple(sorted(unit_id for unit_id, count in counts.items() if count > 1)),
        changed_unit_ids=tuple(unit_id for unit_id in expected if unit_id in changed),
    )
