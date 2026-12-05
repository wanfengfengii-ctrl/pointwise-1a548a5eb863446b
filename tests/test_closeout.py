from tests.http_fixture import HTTPCase, transcript, window


class CloseoutTests(HTTPCase):
    def test_missing_then_complete(self):
        edition = self.issue(self.register())
        self.assertEqual(self.close_session(status=409)['error'], 'not_loaded')
        load_id = self.load(edition)['load_id']
        first = self.claim('r1', load_id)
        error = self.close_session('too-early', status=409)
        self.assertEqual(error, {'error': 'incomplete_delivery', 'missing_unit_ids': [edition['units'][1]['unit_id']]})
        self.assertEqual(self.receipt('r1'), first)
        second = self.claim('r2', load_id)
        book = self.book(self.close_session()['book_id'])
        self.assertEqual(book['edition_id'], edition['edition_id'])
        self.assertEqual(book['load_id'], load_id)
        self.assertEqual([(entry['request_id'], entry['actual_sequence']) for entry in book['entries']],
                         [('r1', 1), ('r2', 2)])
        self.assertEqual([entry['unit'] for entry in book['entries']], [first['unit'], second['unit']])

    def test_same_close_request(self):
        edition = self.issue(self.register())
        load_id = self.load(edition)['load_id']
        self.claim('r1', load_id)
        self.assertEqual(self.close_session('same-close', status=409)['error'], 'incomplete_delivery')
        self.claim('r2', load_id)
        sealed = self.close_session('same-close')
        self.assertEqual(self.close_session('same-close'), sealed)
        self.assertEqual(self.close_session('later-close'), sealed)
        self.assertEqual(self.book(sealed['book_id'])['close_request_id'], 'same-close')

    def test_receipt_after_seal(self):
        edition = self.issue(self.register())
        load_id = self.load(edition)['load_id']
        first = self.claim('r1', load_id)
        self.claim('r2', load_id)
        book_id = self.close_session()['book_id']
        frozen = self.book(book_id)
        self.assertEqual(self.receipt('r1'), first)
        self.assertEqual(self.claim('r1', load_id), first)
        self.assertEqual(self.claim('r1', load_id + 1, status=409)['error'], 'request_conflict')
        self.assertEqual(self.claim('r3', load_id, status=409)['error'], 'exhausted')
        self.assertEqual(frozen['entries'][0]['actual_sequence'], first['actual_sequence'])
        self.assertEqual(frozen['entries'][0]['unit'], first['unit'])
        self.assertEqual(self.book(book_id), frozen)

    def test_frozen_book_after_new_release(self):
        revision = self.register([transcript(0, 500, '开头'), transcript(600, 900, '结尾')])
        original = self.issue(revision, [window(200, 500), window(600, 700)])
        load_id = self.load(original)['load_id']
        self.claim('r1', load_id)
        self.claim('r2', load_id)
        book_id = self.close_session()['book_id']
        before = self.book(book_id)
        later = self.issue(revision, [window(600, 700), window(200, 500)])
        self.assertNotEqual(later['edition_id'], original['edition_id'])
        self.assertEqual([unit['text'] for unit in later['units']], ['结尾', '开头'])
        self.workshop.restart()
        after = self.book(book_id)
        self.assertEqual(after, before)
        self.assertEqual(after['edition_id'], original['edition_id'])
        self.assertEqual([entry['unit'] for entry in after['entries']], original['units'])
        self.assertEqual([(entry['actual_sequence'], entry['unit']['text'],
                           entry['unit']['source']['start_ms'], entry['unit']['source']['end_ms'])
                          for entry in after['entries']], [(1, '开头', 200, 500), (2, '结尾', 600, 700)])

    def test_unknown_book(self):
        self.assertEqual(self.book(88888, status=404), {'error': 'unknown_book'})

    def test_restart_preserves_user_data(self):
        session = '补录场/二'
        revision = self.register([transcript(10, 70, '会后记录')], recording_id='afterword', duration_ms=150)
        edition = self.issue(revision, [window(20, 100)])
        load = self.load(edition, session_id=session)
        receipt = self.claim('现场/1', load['load_id'], session_id=session)
        closed = self.close_session('完成', session_id=session)
        snapshot = self.book(closed['book_id'])
        self.workshop.restart()
        self.assertEqual(self.load(edition, session_id=session), load)
        self.assertEqual(self.receipt('现场/1', session_id=session), receipt)
        self.assertEqual(self.close_session('复查', session_id=session), closed)
        self.assertEqual(self.book(closed['book_id']), snapshot)
        reissue = self.issue(revision, [window(20, 100)])
        self.assertNotEqual(reissue['edition_id'], edition['edition_id'])
        self.assertEqual(reissue['units'][0]['source'], edition['units'][0]['source'])
        self.assertEqual(reissue['units'][0]['text'], '会后记录')
        new_revision = self.register([transcript(0, 40, '次日')], recording_id='next-day', duration_ms=50)
        self.assertNotEqual(new_revision, revision)
        self.assertEqual(self.issue(new_revision, [window(0, 50)])['units'][0]['text'], '次日')
