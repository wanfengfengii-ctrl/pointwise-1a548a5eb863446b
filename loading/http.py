from contextlib import closing
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler
import json
import sqlite3
from urllib.parse import unquote, urlsplit

from closeout.catalog import UnknownBook, get_book, serialize_book
from closeout.seal import CloseoutConflict, seal_session
from display.advance import DeliveryConflict, claim_next
from display.receipts import serialize_receipt
from display.status import UnknownReceipt, lookup_receipt
from edition.arrange import InvalidEdition, UnknownRevision, issue_edition
from edition.releases import serialize_edition
from loading.database import is_database_id, open_database
from loading.sessions import LoadConflict, load_session
from loading.tails import TailConflict, TailPending, UnknownTail, prepare_tail, swap_tail_order
from source.intake import InvalidSource, register_source


class _RequestProblem(Exception):
    def __init__(self, status: int, reason: str, message: str | None = None):
        super().__init__(reason)
        self.status = status
        self.payload = {'error': reason}
        if message is not None:
            self.payload['message'] = message


def _nonblank(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _RequestProblem(422, 'invalid_request', f'{name} must be a nonblank string')
    return value


def _database_id(value: object, name: str) -> int:
    if not is_database_id(value):
        raise _RequestProblem(422, 'invalid_request', f'{name} must be a positive database identifier')
    return value


def _parse_book_id(segment: str) -> int:
    if len(segment) > 19 or not segment.isascii() or not segment.isdecimal():
        raise UnknownBook(segment)
    book_id = int(segment)
    if not is_database_id(book_id):
        raise UnknownBook(segment)
    return book_id


def _path_parts(target: str) -> list[str]:
    try:
        raw_path = urlsplit(target).path
        return [unquote(part, errors='strict') for part in raw_path.split('/')[1:]]
    except ValueError as error:
        raise _RequestProblem(400, 'invalid_path') from error


def _post(connection: sqlite3.Connection, parts: list[str], payload: dict) -> tuple[int, dict]:
    if parts == ['sources']:
        return 201, {'revision_id': register_source(connection, payload)}
    if parts == ['editions']:
        return 201, serialize_edition(issue_edition(connection, payload))

    if len(parts) == 3 and parts[0] == 'sessions':
        session_id = _nonblank(parts[1], 'session_id')
        operation = parts[2]
        if operation == 'load':
            edition_id = _database_id(payload.get('edition_id'), 'edition_id')
            load = load_session(connection, session_id, edition_id, payload.get('units'))
            return 200, asdict(load)
        if operation == 'next':
            request_id = _nonblank(payload.get('request_id'), 'request_id')
            load_id = _database_id(payload.get('load_id'), 'load_id')
            return 200, serialize_receipt(claim_next(connection, session_id, request_id, load_id))
        if operation == 'tail':
            request_id = _nonblank(payload.get('request_id'), 'request_id')
            load_id = _database_id(payload.get('load_id'), 'load_id')
            return 200, prepare_tail(connection, session_id, request_id, load_id)
        if operation == 'tail-swap':
            request_id = _nonblank(payload.get('request_id'), 'request_id')
            tail_id = _nonblank(payload.get('tail_id'), 'tail_id')
            return 200, swap_tail_order(connection, session_id, request_id, tail_id)
        if operation == 'close':
            request_id = _nonblank(payload.get('request_id'), 'request_id')
            return 200, {'book_id': seal_session(connection, session_id, request_id)}
    raise _RequestProblem(404, 'route_not_found')


def _get(connection: sqlite3.Connection, parts: list[str]) -> tuple[int, dict]:
    if len(parts) == 4 and parts[0] == 'sessions' and parts[2] == 'receipts':
        session_id = _nonblank(parts[1], 'session_id')
        request_id = _nonblank(parts[3], 'request_id')
        return 200, serialize_receipt(lookup_receipt(connection, session_id, request_id))
    if len(parts) == 2 and parts[0] == 'books':
        return 200, serialize_book(get_book(connection, _parse_book_id(parts[1])))
    raise _RequestProblem(404, 'route_not_found')


class SubtitleRequestHandler(BaseHTTPRequestHandler):
    timeout = 10.0

    def do_GET(self) -> None:
        self._handle(post=False)

    def do_POST(self) -> None:
        self._handle(post=True)

    def _read_json_object(self) -> dict:
        if self.headers.get_content_type() != 'application/json':
            raise _RequestProblem(400, 'invalid_json', 'expected application/json')
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if size < 1:
                raise ValueError('expected a request body')
            body = self.rfile.read(size)
            if len(body) != size:
                raise ValueError('incomplete request body')
            payload = json.loads(body.decode('utf-8'))
            # Enforce Unicode strings and finite JSON numbers before binding SQLite values.
            json.dumps(payload, ensure_ascii=False, allow_nan=False).encode('utf-8')
        except (ValueError, OverflowError, RecursionError, TimeoutError) as error:
            raise _RequestProblem(400, 'invalid_json', 'expected a complete UTF-8 JSON body') from error
        if not isinstance(payload, dict):
            raise _RequestProblem(422, 'invalid_request', 'expected a JSON object')
        return payload

    def _handle(self, *, post: bool) -> None:
        try:
            parts = _path_parts(self.path)
            payload = self._read_json_object() if post else None
            with closing(open_database(self.server.database_path)) as connection:
                status, response = _post(connection, parts, payload) if post else _get(connection, parts)
        except _RequestProblem as error:
            status, response = error.status, error.payload
        except InvalidSource as error:
            status, response = 422, {'error': 'invalid_source', 'message': str(error)}
        except InvalidEdition as error:
            status, response = 422, {'error': 'invalid_edition', 'message': str(error)}
        except UnknownRevision:
            status, response = 404, {'error': 'unknown_revision'}
        except LoadConflict as error:
            status, response = 409, {'error': error.reason, **error.details}
        except DeliveryConflict as error:
            status, response = 409, {'error': error.reason}
        except TailConflict as error:
            status, response = 409, {'error': error.reason}
        except TailPending:
            status, response = 202, {'error': 'pending_verification'}
        except UnknownTail:
            status, response = 404, {'error': 'unknown_tail'}
        except UnknownReceipt:
            status, response = 404, {'error': 'unknown_receipt'}
        except CloseoutConflict as error:
            status, response = 409, {'error': error.reason}
            if error.missing_unit_ids:
                response['missing_unit_ids'] = list(error.missing_unit_ids)
        except UnknownBook:
            status, response = 404, {'error': 'unknown_book'}
        except sqlite3.Error as error:
            self.log_error('SQLite request failed: %s', error)
            status, response = 500, {'error': 'storage_error'}
        self._send_json(status, response)

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        try:
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (ConnectionError, TimeoutError):
            self.close_connection = True
