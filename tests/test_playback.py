from copy import deepcopy

from tests.http_fixture import HTTPCase, session_path


class PlaybackTests(HTTPCase):
    def test_mixed_edition(self):
        revision = self.register()
        target = self.issue(revision)
        other = self.issue(revision)
        first, second = target['units']
        foreign = other['units'][0]
        self.assertEqual((foreign['text'], foreign['source']), (first['text'], first['source']))
        error = self.load(target, units=[foreign, second], status=409)
        self.assertEqual(error['error'], 'manifest_mismatch')
        self.assertEqual(error['missing_unit_ids'], [first['unit_id']])
        self.assertEqual(error['unexpected_unit_ids'], [foreign['unit_id']])
        self.assertEqual(self.claim('r1', 1, status=409)['error'], 'not_loaded')
        self.assertEqual(self.receipt('r1', status=404)['error'], 'unknown_receipt')

    def test_same_edition_tamper(self):
        edition = self.issue(self.register())
        tampered = deepcopy(edition['units'])
        tampered[0]['source']['end_ms'] -= 1
        error = self.load(edition, units=tampered, status=409)
        self.assertEqual(error['error'], 'manifest_mismatch')
        self.assertEqual(error['changed_unit_ids'], [edition['units'][0]['unit_id']])
        self.assertEqual(error['missing_unit_ids'], [])
        self.assertEqual(self.claim('r1', 1, status=409)['error'], 'not_loaded')
        self.assertEqual(self.receipt('r1', status=404)['error'], 'unknown_receipt')

    def test_corrected_load(self):
        revision = self.register()
        edition = self.issue(revision)
        other = self.issue(revision)
        mismatch = [edition['units'][0], other['units'][1]]
        self.assertEqual(self.load(edition, units=mismatch, status=409)['error'], 'manifest_mismatch')
        load = self.load(edition)
        self.assertEqual(load['unit_count'], 2)
        receipt = self.claim('corrected-r1', load['load_id'])
        self.assertEqual(receipt['edition_id'], edition['edition_id'])
        self.assertEqual(receipt['actual_sequence'], 1)
        self.assertEqual(receipt['unit'], edition['units'][0])
        self.assertEqual(self.load(other, status=409)['error'], 'session_already_loaded')
        self.assertEqual(self.claim('corrected-r2', load['load_id'])['unit'], edition['units'][1])

    def test_incomplete_duplicate_and_unknown_manifest(self):
        edition = self.issue(self.register())
        first, second = edition['units']
        error = self.load(edition, units=[first, first], status=409)
        self.assertEqual(error['duplicate_unit_ids'], [first['unit_id']])
        self.assertEqual(error['missing_unit_ids'], [second['unit_id']])
        unknown = self.load({'edition_id': edition['edition_id'] + 10, 'units': []}, status=409)
        self.assertEqual(unknown['error'], 'unknown_edition')
        malformed = self.load(edition, units=[{'unit_id': first['unit_id']}], status=409)
        self.assertEqual(malformed['error'], 'invalid_manifest')
        self.assertEqual(self.receipt('r1', status=404)['error'], 'unknown_receipt')

    def test_equal_text_distinct_delivery(self):
        revision = self.register()
        edition = self.issue(revision)
        load_id = self.load(edition)['load_id']
        self.assertEqual(self.claim('wrong-load', load_id + 1, status=409)['error'], 'load_mismatch')
        self.assertEqual(self.receipt('wrong-load', status=404)['error'], 'unknown_receipt')
        receipts = [self.claim('r1', load_id), self.claim('r2', load_id)]
        self.assertEqual([receipt['actual_sequence'] for receipt in receipts], [1, 2])
        self.assertEqual([receipt['unit']['text'] for receipt in receipts], ['欢迎', '欢迎'])
        self.assertNotEqual(receipts[0]['unit']['unit_id'], receipts[1]['unit']['unit_id'])
        self.assertEqual([receipt['unit'] for receipt in receipts], edition['units'])
        self.assertEqual([receipt['unit']['source'] for receipt in receipts], [
            {'recording_id': 'test-recording', 'revision_id': revision, 'start_ms': 0, 'end_ms': 500},
            {'recording_id': 'test-recording', 'revision_id': revision, 'start_ms': 600, 'end_ms': 900},
        ])
        self.assertEqual(self.receipt('r1'), receipts[0])
        self.assertEqual(self.receipt('r2'), receipts[1])

    def test_load_repeat(self):
        edition = self.issue(self.register())
        load = self.load(edition)
        self.assertEqual(self.claim('first', load['load_id'])['unit'], edition['units'][0])
        self.assertEqual(self.load(edition, units=edition['units'][:1], status=409)['error'], 'manifest_mismatch')
        self.assertEqual(self.load(edition), load)
        second = self.claim('second', load['load_id'])
        self.assertEqual((second['unit'], second['actual_sequence']), (edition['units'][1], 2))

    def test_manifest_order(self):
        edition = self.issue(self.register())
        load_id = self.load(edition, units=list(reversed(edition['units'])))['load_id']
        played = [self.claim(request, load_id)['unit'] for request in ('first', 'second')]
        self.assertEqual(played, edition['units'])

    def test_reopen_after_lost_delivery_reply(self):
        edition = self.issue(self.register())
        load_id = self.load(edition)['load_id']
        self.workshop.exchange('POST', session_path('screening', 'next'), {
            'request_id': 'lost-first', 'load_id': load_id,
        }, discard_reply=True)
        self.workshop.restart()
        first = self.receipt('lost-first')
        self.assertEqual((first['unit'], first['actual_sequence']), (edition['units'][0], 1))
        self.assertEqual(self.claim('lost-first', load_id), first)
        second = self.claim('second', load_id)
        self.assertEqual((second['unit'], second['actual_sequence']), (edition['units'][1], 2))

    def test_rollback_before_receipt(self):
        edition = self.issue(self.register())
        load_id = self.load(edition)['load_id']
        self.execute_test_sql('''
            CREATE TRIGGER test_refuse_delivery_receipt BEFORE INSERT ON delivery_receipts
            BEGIN SELECT RAISE(ABORT, 'injected test write failure'); END
        ''')
        self.assertEqual(self.claim('retry-first', load_id, status=500)['error'], 'storage_error')
        self.assertEqual(self.receipt('retry-first', status=404)['error'], 'unknown_receipt')
        self.execute_test_sql('DROP TRIGGER test_refuse_delivery_receipt')
        self.workshop.restart()
        first = self.claim('retry-first', load_id)
        self.assertEqual((first['unit'], first['actual_sequence']), (edition['units'][0], 1))
        self.assertEqual(self.receipt('retry-first'), first)
        second = self.claim('second', load_id)
        self.assertEqual((second['unit'], second['actual_sequence']), (edition['units'][1], 2))

    def test_replay_after_exhaustion(self):
        edition = self.issue(self.register())
        load_id = self.load(edition)['load_id']
        first = self.claim('r1', load_id)
        self.claim('r2', load_id)
        self.workshop.restart()
        self.assertEqual(self.receipt('r1'), first)
        self.assertEqual(self.claim('r1', load_id), first)
        self.assertEqual(self.claim('r1', load_id + 1, status=409)['error'], 'request_conflict')
        self.assertEqual(self.claim('r3', load_id, status=409)['error'], 'exhausted')
        self.assertEqual(self.receipt('r3', status=404)['error'], 'unknown_receipt')
