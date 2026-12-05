from contextlib import closing
from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from urllib.parse import quote

from loading.database import open_database
from loading.server import create_server


def window(start_ms, end_ms):
    return {'start_ms': start_ms, 'end_ms': end_ms}


def transcript(start_ms, end_ms, text):
    return {**window(start_ms, end_ms), 'text': text}


def session_path(session_id, operation):
    return f'/sessions/{quote(session_id, safe="")}/{operation}'


class WorkshopHTTP:
    def __init__(self, database_path):
        self.database_path = database_path
        self.server = None
        self.thread = None

    def start(self):
        self.server = create_server(self.database_path, port=0)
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

    def exchange(self, method, path, payload=None, *, discard_reply=False):
        host, port = self.server.server_address
        with closing(HTTPConnection(host, port, timeout=10.0)) as connection:
            if payload is None:
                connection.request(method, path)
            else:
                body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
                connection.request(method, path, body=body, headers={'Content-Type': 'application/json'})
            with closing(connection.getresponse()) as response:
                if discard_reply:
                    # Response headers only arrive after the handler's business commit.
                    # The caller discards the response without consuming its status or JSON.
                    return None
                return response.status, json.loads(response.read())


class HTTPCase(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory(prefix='hexi-subtitles-')
        self.addCleanup(directory.cleanup)
        self.workshop = WorkshopHTTP(Path(directory.name) / 'workshop.sqlite3')
        self.addCleanup(self.workshop.stop)
        self.workshop.start()

    def call(self, method, path, payload=None, *, status=200):
        actual_status, response = self.workshop.exchange(method, path, payload)
        self.assertEqual(actual_status, status, response)
        return response

    def register(self, segments=None, *, recording_id='test-recording', duration_ms=1600):
        if segments is None:
            segments = [transcript(0, 500, '欢迎'), transcript(600, 900, '欢迎')]
        response = self.call('POST', '/sources', {
            'recording_id': recording_id,
            'duration_ms': duration_ms,
            'segments': segments,
        }, status=201)
        return response['revision_id']

    def issue(self, revision_id, cuts=None, *, status=201):
        if cuts is None:
            cuts = [window(0, 900)]
        return self.call('POST', '/editions', {'revision_id': revision_id, 'cuts': cuts}, status=status)

    def load(self, edition, *, session_id='screening', units=None, status=200):
        return self.call('POST', session_path(session_id, 'load'), {
            'edition_id': edition['edition_id'],
            'units': edition['units'] if units is None else units,
        }, status=status)

    def claim(self, request_id, load_id, *, session_id='screening', status=200):
        return self.call('POST', session_path(session_id, 'next'), {
            'request_id': request_id, 'load_id': load_id,
        }, status=status)

    def receipt(self, request_id, *, session_id='screening', status=200):
        operation = f'receipts/{quote(request_id, safe="")}'
        return self.call('GET', session_path(session_id, operation), status=status)

    def close_session(self, request_id='end', *, session_id='screening', status=200):
        return self.call('POST', session_path(session_id, 'close'), {'request_id': request_id}, status=status)

    def book(self, book_id, *, status=200):
        return self.call('GET', f'/books/{book_id}', status=status)

    def revision_count(self):
        with closing(open_database(self.workshop.database_path)) as connection:
            return connection.execute('SELECT COUNT(*) FROM source_revisions').fetchone()[0]

    def execute_test_sql(self, statement):
        with closing(open_database(self.workshop.database_path)) as connection:
            connection.execute(statement)
