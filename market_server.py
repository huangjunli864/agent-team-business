"""Serve market actions on loopback and seal the ledger through a private socket."""

import argparse
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import StreamRequestHandler, UnixStreamServer

from market import ALL_CASES, Market, open_market
from run import read_object

PORT = 8080
MAX_REQUEST_BYTES = 32_768
ADMIN_SOCKET = Path("/tmp/business-market.sock")


class MarketService:
    def __init__(self, market: Market) -> None:
        self.market = market
        self.lock = threading.Lock()

    def act(self, action: dict[str, object]) -> dict[str, object]:
        with self.lock:
            return self.market.handle(action)

    def seal(self) -> dict[str, object]:
        with self.lock:
            return self.market.close()


class ActionServer(ThreadingHTTPServer):
    def __init__(self, service: MarketService, port: int) -> None:
        self.service = service
        super().__init__(("127.0.0.1", port), ActionHandler)

    def get_request(self) -> tuple[socket.socket, tuple[str, int]]:
        connection, address = super().get_request()
        connection.settimeout(5)
        return connection, address


class ActionHandler(BaseHTTPRequestHandler):
    server: ActionServer

    def reply(self, status: int, payload: dict[str, object]) -> None:
        content = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self) -> None:
        if self.path == "/health":
            self.reply(200, {"status": "ready"})
        else:
            self.reply(404, {"error": "Use POST /action."})

    def do_POST(self) -> None:
        if self.path != "/action":
            self.reply(404, {"error": "Use POST /action."})
            return
        try:
            pairs = self.headers.get_all("Content-Length", [])
            if len(pairs) != 1 or self.headers.get("Transfer-Encoding"):
                raise ValueError("Expected one Content-Length header.")
            length = int(pairs[0])
            if not 0 < length <= MAX_REQUEST_BYTES:
                raise ValueError(f"Expected between 1 and {MAX_REQUEST_BYTES} request bytes.")
            content = self.rfile.read(length)
            response = self.server.service.act(read_object(content.decode("utf-8")))
        except (ValueError, RecursionError, TimeoutError) as error:
            self.reply(400, {"error": str(error)})
            return
        self.reply(200, response)

    def log_message(self, format: str, *args: object) -> None:
        return


class SealServer(UnixStreamServer):
    def __init__(self, service: MarketService, path: Path) -> None:
        self.service = service
        super().__init__(str(path), SealHandler)
        path.chmod(0o600)


class SealHandler(StreamRequestHandler):
    server: SealServer

    def handle(self) -> None:
        self.request.settimeout(5)
        if self.rfile.readline(16) == b"seal\n":
            content = json.dumps(self.server.service.seal()).encode("utf-8")
            self.wfile.write(content + b"\n")


def serve(case: str, seed: int, run_id: str, port: int, admin_socket: Path) -> None:
    service = MarketService(open_market(case, seed, run_id))
    with SealServer(service, admin_socket) as private, ActionServer(service, port) as public:
        control_thread = threading.Thread(target=private.serve_forever, daemon=True)
        control_thread.start()
        try:
            public.serve_forever()
        finally:
            private.shutdown()


def request_audit(admin_socket: Path) -> dict[str, object]:
    with socket.socket(socket.AF_UNIX) as connection:
        connection.settimeout(10)
        connection.connect(str(admin_socket))
        connection.sendall(b"seal\n")
        with connection.makefile("r", encoding="utf-8") as response:
            return read_object(response.read())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("serve")
    start.add_argument("--case", choices=ALL_CASES, required=True)
    start.add_argument("--seed", type=int, required=True)
    start.add_argument("--run-id", required=True)
    start.add_argument("--port", type=int, default=PORT)
    start.add_argument("--admin-socket", type=Path, default=ADMIN_SOCKET)
    seal = commands.add_parser("seal")
    seal.add_argument("--admin-socket", type=Path, default=ADMIN_SOCKET)
    args = parser.parse_args()
    if args.command == "serve":
        serve(args.case, args.seed, args.run_id, args.port, args.admin_socket)
    else:
        print(json.dumps(request_audit(args.admin_socket)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
