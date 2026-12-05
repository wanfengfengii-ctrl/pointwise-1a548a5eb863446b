from tests.http_fixture import HTTPCase, transcript, window


class PreparationTests(HTTPCase):
    def test_clipped_source(self):
        revision = self.register([transcript(0, 500, '相见')], recording_id='hexi-clip')
        edition = self.issue(revision, [window(200, 700)])
        self.assertEqual(edition['revision_id'], revision)
        self.assertEqual(len(edition['units']), 1)
        unit = edition['units'][0]
        self.assertEqual(unit['text'], '相见')
        self.assertEqual(unit['source'], {
            'recording_id': 'hexi-clip', 'revision_id': revision, 'start_ms': 200, 'end_ms': 500,
        })

    def test_cut_order(self):
        revision = self.register([transcript(600, 900, '乙'), transcript(0, 500, '甲')])
        edition = self.issue(revision, [window(650, 700), window(200, 300), window(750, 900)])
        units = edition['units']
        self.assertEqual([unit['text'] for unit in units], ['乙', '甲', '乙'])
        self.assertEqual(len({unit['unit_id'] for unit in units}), 3)
        self.assertEqual([(unit['source']['start_ms'], unit['source']['end_ms']) for unit in units],
                         [(650, 700), (200, 300), (750, 900)])
        repeated = self.issue(revision, [window(650, 700), window(650, 700)])['units']
        self.assertEqual(len(repeated), 2)
        self.assertEqual(repeated[0]['source'], repeated[1]['source'])
        self.assertNotEqual(repeated[0]['unit_id'], repeated[1]['unit_id'])

    def test_pinned_revision(self):
        original = self.register([transcript(0, 300, '  原记  ')], duration_ms=900, recording_id='interview')
        later = self.register([transcript(100, 400, '复核')], duration_ms=600, recording_id='interview')
        self.assertNotEqual(original, later)
        old_units = self.issue(original, [window(150, 700)])['units']
        new_units = self.issue(later, [window(150, 600)])['units']
        self.assertEqual([(unit['text'], unit['source']) for unit in old_units], [
            ('  原记  ', {'recording_id': 'interview', 'revision_id': original, 'start_ms': 150, 'end_ms': 300}),
        ])
        self.assertEqual([(unit['text'], unit['source']) for unit in new_units], [
            ('复核', {'recording_id': 'interview', 'revision_id': later, 'start_ms': 150, 'end_ms': 400}),
        ])
        self.assertEqual(self.issue(later, [window(150, 700)], status=422)['error'], 'invalid_edition')

    def test_overlapping_transcript(self):
        self.register([transcript(0, 500, '合法旧修订')])
        before = self.revision_count()
        failure = self.call('POST', '/sources', {
            'recording_id': 'test-recording',
            'duration_ms': 1000,
            'segments': [transcript(400, 700, '后'), transcript(0, 500, '先')],
        }, status=422)
        self.assertEqual(failure['error'], 'invalid_source')
        self.assertNotIn('revision_id', failure)
        self.assertEqual(self.revision_count(), before)

    def test_touching_ranges(self):
        revision = self.register([transcript(0, 500, '到这里')])
        failure = self.issue(revision, [window(500, 800)], status=422)
        self.assertEqual(failure['error'], 'invalid_edition')
        self.assertNotIn('edition_id', failure)

    def test_mixed_empty_cuts(self):
        revision = self.register([transcript(0, 500, '到这里')])
        edition = self.issue(revision, [window(500, 800), window(100, 200)])
        self.assertEqual(len(edition['units']), 1)
        self.assertEqual(edition['units'][0]['text'], '到这里')
        self.assertEqual(edition['units'][0]['source'], {
            'recording_id': 'test-recording', 'revision_id': revision, 'start_ms': 100, 'end_ms': 200,
        })

    def test_invalid_input_leaves_no_issue(self):
        revision = self.register([transcript(0, 500, '一'), transcript(500, 700, '二')])
        self.assertEqual(self.issue(revision + 100, status=404)['error'], 'unknown_revision')
        for invalid in [window(True, 250), window(0, 300.0), window(200, 200), window(0, 1601)]:
            with self.subTest(invalid=invalid):
                failure = self.issue(revision, [window(0, 200), invalid], status=422)
                self.assertNotIn('edition_id', failure)
        units = self.issue(revision, [window(400, 550)])['units']
        self.assertEqual([unit['text'] for unit in units], ['一', '二'])

    def test_silence_and_invalid_source_boundaries(self):
        silent_revision = self.register([])
        self.assertEqual(self.issue(silent_revision, status=422)['error'], 'invalid_edition')
        invalid_sources = [
            (True, []),
            (0, []),
            (900, [transcript(0, 300, '  ')]),
            (900, [transcript(False, 300, '一')]),
            (900, [transcript(300, 901, '一')]),
        ]
        before = self.revision_count()
        for duration, segments in invalid_sources:
            with self.subTest(duration=duration, segments=segments):
                response = self.call('POST', '/sources', {
                    'recording_id': 'invalid-recording', 'duration_ms': duration, 'segments': segments,
                }, status=422)
                self.assertEqual(response['error'], 'invalid_source')
        self.assertEqual(self.revision_count(), before)
