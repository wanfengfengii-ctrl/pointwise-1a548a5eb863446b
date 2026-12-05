import argparse
from contextlib import closing
from http.server import ThreadingHTTPServer
from pathlib import Path

from closeout.storage import ensure_closeout_schema
from display.storage import ensure_display_schema
from edition.storage import ensure_edition_schema
from loading.database import open_database, write_transaction
from loading.http import SubtitleRequestHandler
from loading.storage import ensure_loading_schema
from loading.tail_storage import ensure_tail_schema
from source.storage import ensure_source_schema


def initialize_database(database_path: str | Path) -> None:
    with closing(open_database(database_path)) as connection:
        with write_transaction(connection):
            ensure_source_schema(connection)
            ensure_edition_schema(connection)
            ensure_loading_schema(connection)
            ensure_display_schema(connection)
            ensure_closeout_schema(connection)
            ensure_tail_schema(connection)


class _SubtitleServer(ThreadingHTTPServer):
    daemon_threads = False

    def __init__(self, database_path: str | Path, port: int):
        self.database_path = database_path
        super().__init__(('127.0.0.1', port), SubtitleRequestHandler)


def create_server(database_path: str | Path, port: int) -> ThreadingHTTPServer:
    initialize_database(database_path)
    return _SubtitleServer(database_path, port)


def run_server(database_path: str | Path, port: int = 8765) -> None:
    with create_server(database_path, port) as server:
        host, actual_port = server.server_address
        print(f'Subtitle service listening on {host}:{actual_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description='Run the local fixed-edition subtitle service')
    parser.add_argument('--db', type=Path, required=True, help='SQLite database path')
    parser.add_argument('--port', type=int, default=8765, help='loopback HTTP port')
    arguments = parser.parse_args(argv)
    if not 0 <= arguments.port <= 65535:
        parser.error('--port must be between 0 and 65535')
    run_server(arguments.db, arguments.port)


if __name__ == '__main__':
    main()
