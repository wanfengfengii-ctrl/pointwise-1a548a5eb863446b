import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import quote

from display.screen_server import create_server as create_screen_server
from tests.http_fixture import HTTPCase, session_path, transcript, window
from tests.tail_lab import Relay, exchange


class ScreenHTTP:
    def __init__(self, database_path):
        self.database_path = database_path
        self.server = None
        self.thread = None

    def start(self):
        self.server = create_screen_server(self.database_path, port=0)
        self.thread = Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.02})
        self.thread.start()

    def stop(self):
        if self.server is None:
            return
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()
        self.server = None
        self.thread = None

    def restart(self):
        self.stop()
        self.start()

    @property
    def url(self):
        host, port = self.server.server_address
        return f'http://{host}:{port}'

    def exchange(self, method, path, payload=None):
        return exchange(self.server.server_address, method, path, payload)


class TailHTTPCase(HTTPCase):
    "Workbench plus an independent screen machine, joined by HEXI_SCREEN_URL."

    def setUp(self):
        super().setUp()
        directory = TemporaryDirectory(prefix='hexi-screen-')
        self.addCleanup(directory.cleanup)
        self.screen = ScreenHTTP(Path(directory.name) / 'screen.sqlite3')
        self.addCleanup(self.screen.stop)
        self.screen.start()
        self._previous_screen_url = os.environ.get('HEXI_SCREEN_URL')
        self.addCleanup(self._restore_screen_url)
        self.point_screen_at(self.screen.url)

    def _restore_screen_url(self):
        if self._previous_screen_url is None:
            os.environ.pop('HEXI_SCREEN_URL', None)
        else:
            os.environ['HEXI_SCREEN_URL'] = self._previous_screen_url

    def point_screen_at(self, url):
        os.environ['HEXI_SCREEN_URL'] = url

    def use_relay(self):
        "Route workbench-to-screen traffic through a fault-injection relay."
        relay = Relay(self.screen.server.server_address)
        relay.__enter__()
        self.addCleanup(relay.__exit__, None, None, None)
        host, port = relay.address
        self.point_screen_at(f'http://{host}:{port}')
        return relay

    def three_unit_edition(self):
        revision = self.register(
            [transcript(0, 1, 'A'), transcript(1, 2, 'B'), transcript(2, 3, 'C')],
            recording_id='hexi-tail', duration_ms=3,
        )
        return self.issue(revision, [window(0, 3)])

    def prep_tail(self, request_id, load_id, *, session_id='screening', status=200):
        return self.call('POST', session_path(session_id, 'tail'), {
            'request_id': request_id, 'load_id': load_id,
        }, status=status)

    def swap_tail(self, request_id, tail_id, *, session_id='screening', status=200):
        return self.call('POST', session_path(session_id, 'tail-swap'), {
            'request_id': request_id, 'tail_id': tail_id,
        }, status=status)

    def show_tail(self, tail_id, request_id, unit_id, *, status=200):
        return self.screen_call('POST', f'/tails/{quote(tail_id, safe="")}/show', {
            'request_id': request_id, 'unit_id': unit_id,
        }, status=status)

    def screen_receipt(self, tail_id, request_id, *, status=200):
        path = f'/tails/{quote(tail_id, safe="")}/receipts/{quote(request_id, safe="")}'
        return self.screen_call('GET', path, status=status)

    def screen_status(self, tail_id, *, status=200):
        return self.screen_call('GET', f'/tails/{quote(tail_id, safe="")}', status=status)

    def screen_call(self, method, path, payload=None, *, status=200):
        actual_status, response = self.screen.exchange(method, path, payload)
        self.assertEqual(actual_status, status, response)
        return response
