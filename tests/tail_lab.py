from contextlib import closing, contextmanager
from http.client import HTTPConnection, RemoteDisconnected
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock, Thread

from tests.http_fixture import WorkshopHTTP, transcript, window


def exchange(address, method, path, payload=None):
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {} if body is None else {"Content-Type": "application/json"}
    with closing(HTTPConnection(*address, timeout=5)) as client:
        client.request(method, path, body=body, headers=headers)
        with closing(client.getresponse()) as response:
            return response.status, json.loads(response.read())


class _RelayHandler(BaseHTTPRequestHandler):
    def forward(self):
        relay = self.server.relay
        size = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(size) if size else None
        mode = relay.take_fault(self.command, self.path)
        if mode == "cut":
            self.close_connection = True
            return
        headers = {}
        content_type = self.headers.get("Content-Type")
        if content_type is not None:
            headers["Content-Type"] = content_type
        with closing(HTTPConnection(*relay.target, timeout=5)) as client:
            client.request(self.command, self.path, body=body, headers=headers)
            with closing(client.getresponse()) as response:
                status = response.status
                response_type = response.getheader("Content-Type")
                result = response.read()
        if mode == "lose":
            self.close_connection = True
            return
        self.send_response(status)
        if response_type is not None:
            self.send_header("Content-Type", response_type)
        self.send_header("Content-Length", str(len(result)))
        self.end_headers()
        self.wfile.write(result)

    do_GET = forward
    do_POST = forward


class Relay:
    "Forward loopback requests and drop one matching request or reply."

    def __init__(self, target):
        self.target = target
        self._fault = None
        self._lock = Lock()

    def __enter__(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _RelayHandler)
        self.server.relay = self
        self.thread = Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02})
        self.thread.start()
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()

    @property
    def address(self):
        return self.server.server_address

    def arm(self, mode, *, method=None, path=None):
        if mode not in {"cut", "lose"}:
            raise ValueError("expected cut or lose")
        with self._lock:
            if self._fault is not None:
                raise RuntimeError("a fault is already armed")
            self._fault = (mode, method, path)

    def take_fault(self, method, path):
        with self._lock:
            if self._fault is None:
                return None
            mode, wanted_method, wanted_path = self._fault
            if wanted_method not in (None, method) or wanted_path not in (None, path):
                return None
            self._fault = None
            return mode


@contextmanager
def _running_workshop(db):
    app = WorkshopHTTP(db)
    app.start()
    try:
        yield app
    finally:
        app.stop()


def _expect_drop(address, path, payload):
    try:
        exchange(address, "POST", path, payload)
    except RemoteDisconnected:
        return
    raise AssertionError("expected the relay to close the connection")


def main():
    prefix = "/sessions/tail-lab"
    with TemporaryDirectory(prefix="hexi-tail-lab-") as directory:
        root = Path(directory)
        with _running_workshop(root / "workshop.db") as workshop, _running_workshop(root / "other.db") as other:
            status, revision = workshop.exchange("POST", "/sources", {
                "recording_id": "tail-lab", "duration_ms": 3,
                "segments": [transcript(i, i + 1, text) for i, text in enumerate("ABC")],
            })
            assert status == 201, revision
            status, edition = workshop.exchange("POST", "/editions", {**revision, "cuts": [window(0, 3)]})
            assert status == 201, edition
            status, loaded = workshop.exchange("POST", prefix + "/load", {
                "edition_id": edition["edition_id"], "units": edition["units"],
            })
            assert status == 200, loaded
            request_a = {"request_id": "a", "load_id": loaded["load_id"]}
            request_b = {**request_a, "request_id": "b"}
            with Relay(workshop.server.server_address) as relay:
                relay.arm("cut", method="POST", path=prefix + "/next")
                _expect_drop(relay.address, prefix + "/next", request_b)
                blocked, _ = workshop.exchange("GET", prefix + "/receipts/b")
                assert blocked == 404
                relay.arm("lose", method="POST", path=prefix + "/next")
                _expect_drop(relay.address, prefix + "/next", request_a)
                status, first = workshop.exchange("GET", prefix + "/receipts/a")
                assert status == 200 and first["unit"] == edition["units"][0], first
            workshop.restart()
            assert workshop.exchange("POST", prefix + "/next", request_a) == (200, first)
            remote, _ = other.exchange("GET", prefix + "/receipts/a")
            assert remote == 404
            print("POINTWISE_TAIL_LAB", json.dumps({
                "cut_receipt_status": blocked, "isolated_receipt_status": remote, "replayed": first,
            }, ensure_ascii=False))


if __name__ == "__main__":
    main()
