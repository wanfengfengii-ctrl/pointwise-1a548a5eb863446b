import argparse
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
from urllib.parse import unquote, urlsplit

from display.screen_storage import ensure_screen_schema
from display.screen_tails import (
    ScreenConflict,
    UnknownScreenDelivery,
    UnknownScreenReceipt,
    UnknownTail,
    install_tail,
    show_tail,
    swap_tail,
    tail_delivery_for_unit,
    tail_receipt,
    tail_status,
)
from edition.segments import SubtitleUnit, serialize_unit
from loading.database import is_database_id, open_database, write_transaction
from loading.manifest import InvalidManifest, parse_manifest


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


def _base_sequence(value: object) -> int:
    if type(value) is not int or value < 0:
        raise _RequestProblem(422, 'invalid_request', 'base_sequence must be a non-negative integer')
    return value


def _parse_tail_units(value: object) -> tuple[SubtitleUnit, SubtitleUnit]:
    try:
        received = parse_manifest(value)
    except InvalidManifest as error:
        raise _RequestProblem(422, 'invalid_request', str(error)) from error
    if len(received) != 2:
        raise _RequestProblem(422, 'invalid_request', 'a prepared tail holds exactly two units')
    units = tuple(SubtitleUnit(unit.unit_id, unit.text, unit.source) for unit in received)
    if units[0].unit_id == units[1].unit_id:
        raise _RequestProblem(422, 'invalid_request', 'the two tail units must be distinct')
    return units


def _path_parts(target: str) -> list[str]:
    try:
        raw_path = urlsplit(target).path
        return [unquote(part, errors='strict') for part in raw_path.split('/')[1:]]
    except ValueError as error:
        raise _RequestProblem(400, 'invalid_path') from error


def _serialize_delivery(tail, delivery) -> dict:
    unit = next(unit for unit in tail.units if unit.unit_id == delivery.unit_id)
    return {
        'session_id': tail.session_id,
        'request_id': delivery.request_id,
        'load_id': tail.load_id,
        'edition_id': tail.edition_id,
        'actual_sequence': delivery.actual_sequence,
        'unit': serialize_unit(unit),
        'tail_id': tail.tail_id,
    }


def _post(connection: sqlite3.Connection, parts: list[str], payload: dict) -> tuple[int, dict]:
    if parts == ['tails']:
        tail = install_tail(
            connection,
            tail_id=_nonblank(payload.get('tail_id'), 'tail_id'),
            session_id=_nonblank(payload.get('session_id'), 'session_id'),
            edition_id=_database_id(payload.get('edition_id'), 'edition_id'),
            load_id=_database_id(payload.get('load_id'), 'load_id'),
            base_sequence=_base_sequence(payload.get('base_sequence')),
            units=_parse_tail_units(payload.get('units')),
        )
        return 200, {
            'tail_id': tail.tail_id,
            'session_id': tail.session_id,
            'edition_id': tail.edition_id,
            'load_id': tail.load_id,
            'base_sequence': tail.base_sequence,
            'units': [serialize_unit(unit) for unit in tail.units],
        }

    if len(parts) == 3 and parts[0] == 'tails':
        tail_id = _nonblank(parts[1], 'tail_id')
        operation = parts[2]
        if operation == 'swap':
            request_id = _nonblank(payload.get('request_id'), 'request_id')
            unit_ids = swap_tail(connection, tail_id, request_id)
            return 200, {'tail_id': tail_id, 'request_id': request_id, 'unit_ids': list(unit_ids)}
        if operation == 'show':
            request_id = _nonblank(payload.get('request_id'), 'request_id')
            unit_id = _nonblank(payload.get('unit_id'), 'unit_id')
            delivery = show_tail(connection, tail_id, request_id, unit_id)
            tail, _ = tail_status(connection, tail_id)
            return 200, _serialize_delivery(tail, delivery)
    raise _RequestProblem(404, 'route_not_found')


def _get(connection: sqlite3.Connection, parts: list[str]) -> tuple[int, dict]:
    if len(parts) >= 2 and parts[0] == 'tails':
        tail_id = _nonblank(parts[1], 'tail_id')
        if len(parts) == 2:
            tail, deliveries = tail_status(connection, tail_id)
            return 200, {
                'tail_id': tail.tail_id,
                'session_id': tail.session_id,
                'edition_id': tail.edition_id,
                'load_id': tail.load_id,
                'base_sequence': tail.base_sequence,
                'unit_ids': [unit.unit_id for unit in tail.effective_units],
                'swap_request_id': tail.swap_request_id,
                'delivered_unit_ids': [delivery.unit_id for delivery in deliveries],
            }
        if len(parts) == 4 and parts[2] == 'deliveries':
            unit_id = _nonblank(parts[3], 'unit_id')
            delivery = tail_delivery_for_unit(connection, tail_id, unit_id)
            return 200, {
                'tail_id': delivery.tail_id,
                'request_id': delivery.request_id,
                'unit_id': delivery.unit_id,
                'actual_sequence': delivery.actual_sequence,
            }
        if len(parts) == 4 and parts[2] == 'receipts':
            request_id = _nonblank(parts[3], 'request_id')
            delivery = tail_receipt(connection, tail_id, request_id)
            tail, _ = tail_status(connection, tail_id)
            return 200, _serialize_delivery(tail, delivery)
    raise _RequestProblem(404, 'route_not_found')


class ScreenRequestHandler(BaseHTTPRequestHandler):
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
        except ScreenConflict as error:
            status, response = 409, {'error': error.reason}
        except UnknownTail:
            status, response = 404, {'error': 'unknown_tail'}
        except UnknownScreenReceipt:
            status, response = 404, {'error': 'unknown_receipt'}
        except UnknownScreenDelivery:
            status, response = 404, {'error': 'unknown_delivery'}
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


def initialize_database(database_path: str | Path) -> None:
    with closing(open_database(database_path)) as connection:
        with write_transaction(connection):
            ensure_screen_schema(connection)


class _ScreenServer(ThreadingHTTPServer):
    daemon_threads = False

    def __init__(self, database_path: str | Path, port: int):
        self.database_path = database_path
        super().__init__(('127.0.0.1', port), ScreenRequestHandler)


def create_server(database_path: str | Path, port: int) -> ThreadingHTTPServer:
    initialize_database(database_path)
    return _ScreenServer(database_path, port)


def run_server(database_path: str | Path, port: int = 8766) -> None:
    with create_server(database_path, port) as server:
        host, actual_port = server.server_address
        print(f'Screen machine listening on {host}:{actual_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description='Run the loopback tail-card screen machine')
    parser.add_argument('--db', type=Path, required=True, help='SQLite database path')
    parser.add_argument('--port', type=int, default=8766, help='loopback HTTP port')
    arguments = parser.parse_args(argv)
    if not 0 <= arguments.port <= 65535:
        parser.error('--port must be between 0 and 65535')
    run_server(arguments.db, arguments.port)


if __name__ == '__main__':
    main()
