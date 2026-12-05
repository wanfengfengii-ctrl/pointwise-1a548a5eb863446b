"""Loopback HTTP client the workbench uses to reach the screen machine.

The screen machine root address comes from HEXI_SCREEN_URL, read per request so
a restarted screen machine on a fresh port can be picked up without rebuilding
the workbench. Connection failures raise ScreenUnreachable; the screen
machine's 409/404 replies surface as ScreenConflict/ScreenNotFound.
"""
from contextlib import closing
from http.client import HTTPConnection, HTTPException
import json
import os
from urllib.parse import quote, urlsplit


class ScreenUnreachable(Exception):
    pass


class ScreenConflict(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class ScreenNotFound(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def screen_base_url() -> str | None:
    value = os.environ.get('HEXI_SCREEN_URL')
    if value is None or not value.strip():
        return None
    return value.rstrip('/')


def _request(base_url: str, method: str, path: str, payload: dict | None = None) -> dict:
    parts = urlsplit(base_url)
    try:
        host, port = parts.hostname, parts.port
    except ValueError as error:
        raise ScreenUnreachable(f'invalid screen machine address: {base_url!r}') from error
    if parts.scheme != 'http' or not host or port is None:
        raise ScreenUnreachable(f'invalid screen machine address: {base_url!r}')
    body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode('utf-8')
    headers = {} if body is None else {'Content-Type': 'application/json'}
    try:
        with closing(HTTPConnection(host, port, timeout=5.0)) as connection:
            connection.request(method, path, body=body, headers=headers)
            with closing(connection.getresponse()) as response:
                status = response.status
                raw = response.read()
    except (OSError, HTTPException) as error:
        raise ScreenUnreachable(str(error)) from error
    try:
        result = json.loads(raw.decode('utf-8')) if raw else {}
    except ValueError as error:
        raise ScreenUnreachable(f'unparseable screen machine reply: {error}') from error
    if status == 409:
        raise ScreenConflict(result.get('error', 'screen_conflict'))
    if status == 404:
        raise ScreenNotFound(result.get('error', 'not_found'))
    if status != 200:
        raise ScreenUnreachable(f'screen machine answered HTTP {status}')
    return result


def install_tail(base_url: str, payload: dict) -> dict:
    return _request(base_url, 'POST', '/tails', payload)


def swap_tail(base_url: str, tail_id: str, request_id: str) -> dict:
    path = f'/tails/{quote(tail_id, safe="")}/swap'
    return _request(base_url, 'POST', path, {'request_id': request_id})


def tail_status(base_url: str, tail_id: str) -> dict:
    return _request(base_url, 'GET', f'/tails/{quote(tail_id, safe="")}')


def tail_delivery(base_url: str, tail_id: str, unit_id: str) -> dict:
    path = f'/tails/{quote(tail_id, safe="")}/deliveries/{quote(unit_id, safe="")}'
    return _request(base_url, 'GET', path)
