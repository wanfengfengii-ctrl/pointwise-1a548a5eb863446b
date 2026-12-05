import json
from pathlib import Path

from tests.http_fixture import HTTPCase, session_path, window


def describe_unit(unit):
    return [unit['text'], unit['source']['start_ms'], unit['source']['end_ms']]


class DayWorkflowTests(HTTPCase):
    def test_hexi_screening(self):
        sample_path = Path(__file__).resolve().parents[1] / 'samples' / 'hexi.json'
        sample = json.loads(sample_path.read_text(encoding='utf-8'))
        session = sample['session_id']
        registration = self.call('POST', '/sources', sample['source'], status=201)
        revision = registration['revision_id']
        edition = self.issue(revision, sample['cuts'])
        expected_units = [['欢迎', 200, 500], ['欢迎', 600, 700], ['下次见', 1000, 1200]]
        actual_units = [describe_unit(unit) for unit in edition['units']]
        self.assertEqual(actual_units, expected_units)
        unit_ids = [unit['unit_id'] for unit in edition['units']]
        self.assertEqual(len(set(unit_ids)), 3)
        for unit in edition['units']:
            self.assertEqual(unit['source']['revision_id'], revision)
            self.assertEqual(unit['source']['recording_id'], 'hexi-01')

        load_id = self.load(edition, session_id=session, units=list(reversed(edition['units'])))['load_id']
        self.workshop.exchange('POST', session_path(session, 'next'), {
            'request_id': 'r1', 'load_id': load_id,
        }, discard_reply=True)
        self.workshop.restart()
        first = self.receipt('r1', session_id=session)
        self.assertEqual((first['actual_sequence'], first['unit']), (1, edition['units'][0]))
        self.assertEqual(self.claim('r1', load_id, session_id=session), first)
        missing = self.close_session('end-of-day', session_id=session, status=409)
        self.assertEqual(missing, {'error': 'incomplete_delivery', 'missing_unit_ids': unit_ids[1:]})
        second = self.claim('r2', load_id, session_id=session)
        third = self.claim('r3', load_id, session_id=session)
        self.assertEqual([second['actual_sequence'], third['actual_sequence']], [2, 3])
        self.assertEqual([second['unit'], third['unit']], edition['units'][1:])
        book_id = self.close_session('end-of-day', session_id=session)['book_id']
        original_book = self.book(book_id)

        later_cuts = [window(1000, 1200), window(200, 700)]
        later = self.issue(revision, later_cuts)
        self.assertNotEqual(later['edition_id'], edition['edition_id'])
        self.assertEqual([unit['text'] for unit in later['units']], ['下次见', '欢迎', '欢迎'])
        self.workshop.restart()
        reopened_book = self.book(book_id)
        self.assertEqual(reopened_book, original_book)
        self.assertEqual(reopened_book['edition_id'], edition['edition_id'])
        self.assertEqual([entry['unit']['unit_id'] for entry in reopened_book['entries']], unit_ids)
        self.assertEqual(self.receipt('r1', session_id=session), first)

        expected_book = [[1, 'r1', '欢迎', 200, 500], [2, 'r2', '欢迎', 600, 700],
                         [3, 'r3', '下次见', 1000, 1200]]
        actual_book = [[entry['actual_sequence'], entry['request_id'], *describe_unit(entry['unit'])]
                       for entry in reopened_book['entries']]
        self.assertEqual(actual_book, expected_book)
        evidence = {
            'case_id': 'v8',
            'input': {**sample, 'later_cuts': later_cuts},
            'expected': expected_units,
            'actual': actual_units,
            'downstream_expected': expected_book,
            'downstream_actual': actual_book,
            'code_paths': ['source/timing.py', 'edition/segments.py', 'edition/provenance.py',
                           'loading/verification.py', 'display/advance.py', 'closeout/coverage.py',
                           'closeout/seal.py', 'closeout/catalog.py'],
            'oracle': '手算三个正长交集，以请求 r1、r2、r3 对应实际序号一、二、三核对隔日场册。',
        }
        print('POINTWISE_SCENARIO ' + json.dumps(evidence, ensure_ascii=False, separators=(',', ':')), flush=True)
