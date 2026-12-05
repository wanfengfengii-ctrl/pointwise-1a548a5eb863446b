import json
from urllib.parse import quote

from tests.http_fixture import transcript, window
from tests.tail_fixture import TailHTTPCase


class TailPreparationTests(TailHTTPCase):
    def test_prep_blocks_first_claim_but_replays_earlier_receipt(self):
        edition = self.three_unit_edition()
        load_id = self.load(edition)['load_id']
        first = self.claim('a1', load_id)

        prepared = self.prep_tail('prep-1', load_id)
        self.assertEqual(prepared['session_id'], 'screening')
        self.assertEqual(prepared['load_id'], load_id)
        self.assertEqual(prepared['edition_id'], edition['edition_id'])
        self.assertTrue(prepared['tail_id'])
        self.assertEqual(prepared['units'], edition['units'][1:])

        self.assertEqual(self.claim('a1', load_id), first)
        self.assertEqual(self.receipt('a1'), first)
        self.assertEqual(self.claim('a2', load_id, status=409)['error'], 'tail_reserved')
        self.assertEqual(self.receipt('a2', status=404)['error'], 'unknown_receipt')

    def test_prep_idempotency_and_conflicts(self):
        edition = self.three_unit_edition()
        load_id = self.load(edition)['load_id']
        self.claim('a1', load_id)
        prepared = self.prep_tail('prep-1', load_id)

        self.assertEqual(self.prep_tail('prep-1', load_id), prepared)
        self.assertEqual(self.prep_tail('prep-1', load_id + 1, status=409)['error'], 'request_conflict')
        self.assertEqual(self.prep_tail('prep-2', load_id, status=409)['error'], 'tail_already_prepared')

    def test_prep_requires_exactly_two_remaining(self):
        edition = self.three_unit_edition()
        load_id = self.load(edition)['load_id']
        self.assertEqual(self.prep_tail('prep-early', load_id, status=409)['error'], 'tail_not_due')
        self.claim('a1', load_id)
        self.claim('a2', load_id)
        self.assertEqual(self.prep_tail('prep-late', load_id, status=409)['error'], 'tail_not_due')
        self.assertEqual(self.prep_tail('prep-1', load_id + 1, status=409)['error'], 'load_mismatch')
        self.assertEqual(
            self.prep_tail('prep-1', load_id, session_id='other', status=409)['error'], 'not_loaded')

    def test_prep_acceptance_stops_claims_even_while_unverified(self):
        edition = self.three_unit_edition()
        load_id = self.load(edition)['load_id']
        self.claim('a1', load_id)
        self.screen.stop()
        self.assertEqual(self.prep_tail('prep-1', load_id, status=202),
                         {'error': 'pending_verification'})
        self.assertEqual(self.claim('a2', load_id, status=409)['error'], 'tail_reserved')
        self.assertEqual(self.prep_tail('prep-1', load_id, status=202),
                         {'error': 'pending_verification'})

        self.screen.start()
        self.point_screen_at(self.screen.url)
        prepared = self.prep_tail('prep-1', load_id)
        self.assertEqual(prepared['units'], edition['units'][1:])
        status = self.screen_status(prepared['tail_id'])
        self.assertEqual(status['delivered_unit_ids'], [])
        self.assertIsNone(status['swap_request_id'])

    def test_prep_install_reply_lost_then_continued(self):
        edition = self.three_unit_edition()
        load_id = self.load(edition)['load_id']
        self.claim('a1', load_id)
        relay = self.use_relay()
        relay.arm('lose', method='POST', path='/tails')
        self.assertEqual(self.prep_tail('prep-1', load_id, status=202),
                         {'error': 'pending_verification'})
        # The screen machine persisted the preparation; the reply was lost.
        prepared = self.prep_tail('prep-1', load_id)
        self.assertEqual(prepared['tail_id'], 'tail-1')
        self.assertEqual(prepared['units'], edition['units'][1:])
        self.assertEqual(self.screen_status('tail-1')['delivered_unit_ids'], [])

    def test_same_edition_reload_preserves_prep(self):
        edition = self.three_unit_edition()
        load = self.load(edition)
        self.claim('a1', load['load_id'])
        prepared = self.prep_tail('prep-1', load['load_id'])

        self.assertEqual(self.load(edition), load)
        self.assertEqual(self.claim('a2', load['load_id'], status=409)['error'], 'tail_reserved')
        swapped = self.swap_tail('swap-1', prepared['tail_id'])
        self.assertEqual(swapped['unit_ids'], [edition['units'][2]['unit_id'],
                                               edition['units'][1]['unit_id']])

    def test_close_waits_for_tail_verification(self):
        edition = self.three_unit_edition()
        load_id = self.load(edition)['load_id']
        self.claim('a1', load_id)
        self.prep_tail('prep-1', load_id)
        self.assertEqual(self.close_session('end', status=202), {'error': 'pending_verification'})

    def test_two_unit_edition_is_all_tail(self):
        revision = self.register(
            [transcript(0, 1, 'B'), transcript(1, 2, 'C')],
            recording_id='hexi-pair', duration_ms=2,
        )
        edition = self.issue(revision, [window(0, 2)])
        load_id = self.load(edition)['load_id']
        prepared = self.prep_tail('prep-1', load_id)
        self.assertEqual(prepared['units'], edition['units'])
        tail_id = prepared['tail_id']
        unit_b, unit_c = edition['units'][0]['unit_id'], edition['units'][1]['unit_id']

        shown_b = self.show_tail(tail_id, 'show-b', unit_b)
        shown_c = self.show_tail(tail_id, 'show-c', unit_c)
        self.assertEqual((shown_b['actual_sequence'], shown_c['actual_sequence']), (1, 2))
        book_id = self.close_session('end')['book_id']
        book = self.book(book_id)
        self.assertEqual([entry['request_id'] for entry in book['entries']], ['show-b', 'show-c'])
        self.assertEqual(book['tail'], {
            'tail_id': tail_id, 'unit_ids': [unit_b, unit_c], 'swap_request_id': None,
        })


class TailSwapTests(TailHTTPCase):
    def _prepared(self):
        edition = self.three_unit_edition()
        load_id = self.load(edition)['load_id']
        self.claim('a1', load_id)
        prepared = self.prep_tail('prep-1', load_id)
        return edition, load_id, prepared['tail_id']

    def test_swap_unknown_tail(self):
        edition = self.three_unit_edition()
        load_id = self.load(edition)['load_id']
        self.claim('a1', load_id)
        self.assertEqual(self.swap_tail('swap-1', 'tail-404', status=404)['error'], 'unknown_tail')

    def test_swap_success_then_conflicts(self):
        edition, load_id, tail_id = self._prepared()
        swapped = self.swap_tail('swap-1', tail_id)
        self.assertEqual(swapped, {
            'tail_id': tail_id,
            'request_id': 'swap-1',
            'unit_ids': [edition['units'][2]['unit_id'], edition['units'][1]['unit_id']],
        })
        self.assertEqual(self.swap_tail('swap-1', tail_id), swapped)
        self.assertEqual(self.swap_tail('swap-1', 'tail-9', status=404)['error'], 'unknown_tail')
        self.assertEqual(self.swap_tail('swap-2', tail_id, status=409)['error'],
                         'tail_already_swapped')

    def test_swap_waits_for_installation(self):
        edition = self.three_unit_edition()
        load_id = self.load(edition)['load_id']
        self.claim('a1', load_id)
        self.screen.stop()
        self.assertEqual(self.prep_tail('prep-1', load_id, status=202),
                         {'error': 'pending_verification'})
        self.assertEqual(self.swap_tail('swap-1', 'tail-1', status=202),
                         {'error': 'pending_verification'})
        self.screen.start()
        self.point_screen_at(self.screen.url)
        swapped = self.swap_tail('swap-1', 'tail-1')
        self.assertEqual(swapped['unit_ids'], [edition['units'][2]['unit_id'],
                                               edition['units'][1]['unit_id']])

    def test_second_swap_request_conflicts_while_pending(self):
        edition, load_id, tail_id = self._prepared()
        relay = self.use_relay()
        relay.arm('cut', method='POST', path=f'/tails/{tail_id}/swap')
        self.assertEqual(self.swap_tail('swap-1', tail_id, status=202),
                         {'error': 'pending_verification'})
        self.assertEqual(self.swap_tail('swap-2', tail_id, status=409)['error'],
                         'tail_swap_pending')
        swapped = self.swap_tail('swap-1', tail_id)
        self.assertEqual(swapped['unit_ids'], [edition['units'][2]['unit_id'],
                                               edition['units'][1]['unit_id']])
        self.assertEqual(self.swap_tail('swap-2', tail_id, status=409)['error'],
                         'tail_already_swapped')


class TailScenarioTests(TailHTTPCase):
    "The three drills from the tail-card接入约定, each on a fresh session."

    def _loaded_tail(self, session_id):
        edition = self.three_unit_edition()
        load_id = self.load(edition, session_id=session_id)['load_id']
        first = self.claim('a1', load_id, session_id=session_id)
        prepared = self.prep_tail('prep-1', load_id, session_id=session_id)
        return edition, load_id, first, prepared['tail_id']

    def test_swap_then_screen_delivers_without_workbench(self):
        edition, load_id, first, tail_id = self._loaded_tail('swap-day')
        swapped = self.swap_tail('swap-1', tail_id, session_id='swap-day')
        unit_b, unit_c = edition['units'][1]['unit_id'], edition['units'][2]['unit_id']
        self.assertEqual(swapped['unit_ids'], [unit_c, unit_b])

        self.workshop.stop()
        self.screen.restart()
        self.point_screen_at(self.screen.url)

        refused = self.show_tail(tail_id, 'show-b-early', unit_b, status=409)
        self.assertEqual(refused['error'], 'out_of_order')
        self.assertEqual(self.screen_receipt(tail_id, 'show-b-early', status=404)['error'],
                         'unknown_receipt')
        shown_c = self.show_tail(tail_id, 'show-c', unit_c)
        shown_b = self.show_tail(tail_id, 'show-b', unit_b)
        self.assertEqual((shown_c['actual_sequence'], shown_b['actual_sequence']), (2, 3))
        self.assertEqual((shown_c['tail_id'], shown_b['tail_id']), (tail_id, tail_id))
        self.assertEqual(shown_c['unit'], edition['units'][2])
        self.assertEqual(shown_b['unit'], edition['units'][1])

        self.workshop.start()
        book_id = self.close_session('end', session_id='swap-day')['book_id']
        book = self.book(book_id)
        self.assertEqual([entry['request_id'] for entry in book['entries']],
                         ['a1', 'show-c', 'show-b'])
        self.assertEqual([entry['actual_sequence'] for entry in book['entries']], [1, 2, 3])
        self.assertEqual([entry['unit'] for entry in book['entries']], edition['units'][0:1] + [
            edition['units'][2], edition['units'][1]])
        self.assertEqual(book['tail'], {
            'tail_id': tail_id, 'unit_ids': [unit_c, unit_b], 'swap_request_id': 'swap-1',
        })
        self.assertEqual(book['entries'][1]['unit']['source']['start_ms'], 2)
        self.assertEqual(book['entries'][2]['unit']['source']['start_ms'], 1)

        self.workshop.restart()
        self.assertEqual(self.book(book_id), book)
        self.assertEqual(self.close_session('end', session_id='swap-day'), {'book_id': book_id})

    def test_swap_rejected_after_old_order_delivery(self):
        edition, load_id, first, tail_id = self._loaded_tail('blocked-swap')
        unit_b, unit_c = edition['units'][1]['unit_id'], edition['units'][2]['unit_id']
        relay = self.use_relay()
        relay.arm('cut', method='POST', path=f'/tails/{tail_id}/swap')
        self.assertEqual(self.swap_tail('swap-1', tail_id, session_id='blocked-swap', status=202),
                         {'error': 'pending_verification'})

        shown_b = self.show_tail(tail_id, 'show-b', unit_b)
        self.assertEqual(shown_b['actual_sequence'], 2)

        # Communication is back (the one-shot fault is consumed); the settled
        # swap order now conflicts with the delivered old-order first card.
        rejected = self.swap_tail('swap-1', tail_id, session_id='blocked-swap', status=409)
        self.assertEqual(rejected['error'], 'tail_swap_rejected')
        self.assertEqual(self.swap_tail('swap-1', tail_id, session_id='blocked-swap', status=409),
                         rejected)

        shown_c = self.show_tail(tail_id, 'show-c', unit_c)
        self.assertEqual(shown_c['actual_sequence'], 3)

        book_id = self.close_session('end', session_id='blocked-swap')['book_id']
        book = self.book(book_id)
        self.assertEqual([entry['request_id'] for entry in book['entries']],
                         ['a1', 'show-b', 'show-c'])
        self.assertEqual([entry['unit']['unit_id'] for entry in book['entries']],
                         [edition['units'][0]['unit_id'], unit_b, unit_c])
        self.assertEqual(book['tail'], {
            'tail_id': tail_id, 'unit_ids': [unit_b, unit_c], 'swap_request_id': None,
        })

    def test_close_pending_until_both_deliveries_verified(self):
        edition, load_id, first, tail_id = self._loaded_tail('lost-confirm')
        unit_b, unit_c = edition['units'][1]['unit_id'], edition['units'][2]['unit_id']
        relay = self.use_relay()
        relay.arm('lose', method='POST', path=f'/tails/{tail_id}/swap')
        self.assertEqual(self.swap_tail('swap-1', tail_id, session_id='lost-confirm', status=202),
                         {'error': 'pending_verification'})
        # The screen machine installed the new order; the confirmation was lost.
        swapped = self.swap_tail('swap-1', tail_id, session_id='lost-confirm')
        self.assertEqual(swapped['unit_ids'], [unit_c, unit_b])

        shown_c = self.show_tail(tail_id, 'show-c', unit_c)
        shown_b = self.show_tail(tail_id, 'show-b', unit_b)
        self.assertEqual((shown_c['actual_sequence'], shown_b['actual_sequence']), (2, 3))

        relay.arm('cut', method='GET',
                  path=f'/tails/{tail_id}/deliveries/{quote(unit_b, safe="")}')
        self.assertEqual(self.close_session('end', session_id='lost-confirm', status=202),
                         {'error': 'pending_verification'})

        book_id = self.close_session('end', session_id='lost-confirm')['book_id']
        book = self.book(book_id)
        self.assertEqual([entry['request_id'] for entry in book['entries']],
                         ['a1', 'show-c', 'show-b'])
        self.assertEqual(book['tail'], {
            'tail_id': tail_id, 'unit_ids': [unit_c, unit_b], 'swap_request_id': 'swap-1',
        })

        self.workshop.restart()
        self.assertEqual(self.book(book_id), book)

        replayed_c = self.show_tail(tail_id, 'show-c', unit_c)
        self.assertEqual(replayed_c, shown_c)
        self.assertEqual(self.screen_receipt(tail_id, 'show-c'), shown_c)
        self.assertEqual(self.screen_status(tail_id)['delivered_unit_ids'], [unit_c, unit_b])
        conflict = self.show_tail(tail_id, 'show-c', unit_b, status=409)
        self.assertEqual(conflict['error'], 'request_conflict')
        self.assertEqual(self.screen_status(tail_id)['delivered_unit_ids'], [unit_c, unit_b])


class ScreenMachineTests(TailHTTPCase):
    def test_show_enforces_order_and_single_delivery(self):
        edition = self.three_unit_edition()
        load_id = self.load(edition)['load_id']
        self.claim('a1', load_id)
        tail_id = self.prep_tail('prep-1', load_id)['tail_id']
        unit_b, unit_c = edition['units'][1]['unit_id'], edition['units'][2]['unit_id']

        self.assertEqual(self.show_tail(tail_id, 'x1', unit_c, status=409)['error'], 'out_of_order')
        self.assertEqual(self.screen_receipt(tail_id, 'x1', status=404)['error'], 'unknown_receipt')
        self.assertEqual(self.show_tail(tail_id, 'x2', '9:9', status=409)['error'], 'unknown_unit')
        self.assertEqual(self.show_tail('tail-404', 'x3', unit_b, status=404)['error'],
                         'unknown_tail')

        shown_b = self.show_tail(tail_id, 'x4', unit_b)
        self.assertEqual(shown_b['actual_sequence'], 2)
        self.assertEqual(shown_b['unit'], edition['units'][1])
        self.assertEqual(self.show_tail(tail_id, 'x4', unit_b), shown_b)
        self.assertEqual(self.show_tail(tail_id, 'x4', unit_c, status=409)['error'],
                         'request_conflict')
        shown_c = self.show_tail(tail_id, 'x5', unit_c)
        self.assertEqual(shown_c['actual_sequence'], 3)
        self.assertEqual(self.show_tail(tail_id, 'x6', unit_b, status=409)['error'], 'exhausted')
        self.assertEqual(self.screen_receipt(tail_id, 'x4'), shown_b)
        self.assertEqual(self.screen_receipt(tail_id, 'x5'), shown_c)

    def test_screen_restart_keeps_tail_state(self):
        edition = self.three_unit_edition()
        load_id = self.load(edition)['load_id']
        self.claim('a1', load_id)
        tail_id = self.prep_tail('prep-1', load_id)['tail_id']
        unit_b = edition['units'][1]['unit_id']
        self.swap_tail('swap-1', tail_id)
        self.screen.restart()
        status = self.screen_status(tail_id)
        self.assertEqual(status['swap_request_id'], 'swap-1')
        self.assertEqual(status['unit_ids'], [edition['units'][2]['unit_id'], unit_b])
        self.assertEqual(self.show_tail(tail_id, 'x1', unit_b, status=409)['error'], 'out_of_order')


class TailDemoTests(TailHTTPCase):
    def test_hexi_tail_day(self):
        edition = self.three_unit_edition()
        session = 'hexi-tail-day'
        load_id = self.load(edition, session_id=session)['load_id']
        first = self.claim('r1', load_id, session_id=session)
        prepared = self.prep_tail('prep-1', load_id, session_id=session)
        tail_id = prepared['tail_id']
        unit_b, unit_c = edition['units'][1]['unit_id'], edition['units'][2]['unit_id']

        swapped = self.swap_tail('swap-1', tail_id, session_id=session)
        self.assertEqual(swapped['unit_ids'], [unit_c, unit_b])

        # The screen machine carries on alone once the swap is reported.
        self.workshop.stop()
        shown_c = self.show_tail(tail_id, 'show-c', unit_c)
        shown_b = self.show_tail(tail_id, 'show-b', unit_b)
        self.workshop.start()

        book_id = self.close_session('end-of-day', session_id=session)['book_id']
        book = self.book(book_id)
        self.workshop.restart()
        self.assertEqual(self.book(book_id), book)
        self.assertEqual([entry['unit'] for entry in book['entries']],
                         [first['unit'], shown_c['unit'], shown_b['unit']])
        evidence = {
            'case_id': 'hexi-tail-day',
            'tail_id': tail_id,
            'prepared_units': [unit['unit_id'] for unit in prepared['units']],
            'swap': swapped,
            'screen_sequences': [shown_c['actual_sequence'], shown_b['actual_sequence']],
            'book_entries': [
                [entry['actual_sequence'], entry['request_id'], entry['unit']['unit_id']]
                for entry in book['entries']
            ],
            'book_tail': book['tail'],
        }
        print('POINTWISE_SCENARIO ' + json.dumps(evidence, ensure_ascii=False,
                                                 separators=(',', ':')), flush=True)
