import http.client
import json
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


ORGANIZATION = "9cb30480-38d5-4582-b39d-55997921db16"
WORKSPACE = "a2f36acc-6baa-4e08-b976-12373cd9758f"
MAX_BODY = 8 * 1024 * 1024
DISPATCH_PATH = "/api/v1/terraform-rs"


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def is_gcp_dispatch(body):
    context = json.loads(body, object_pairs_hook=unique_object)
    if not isinstance(context, dict):
        raise ValueError("context must be an object")
    return context.get("organizationId") == ORGANIZATION and context.get("workspaceId") == WORKSPACE


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def log_message(self, _format, *args):
        pass

    def respond(self, status):
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

    def do_GET(self):
        self.respond(200 if self.path == "/healthz" else 404)

    def do_POST(self):
        if self.path != DISPATCH_PATH:
            self.respond(404)
            return
        lengths = self.headers.get_all("Content-Length", [])
        authorizations = self.headers.get_all("Authorization", [])
        content_types = self.headers.get_all("Content-Type", [])
        if (
            len(lengths) != 1
            or len(lengths[0]) > 10
            or not lengths[0].isascii()
            or not lengths[0].isdigit()
            or self.headers.get_all("Transfer-Encoding")
            or len(authorizations) != 1
            or not authorizations[0].startswith("Bearer ")
            or len(content_types) != 1
            or content_types[0].split(";", 1)[0].strip().lower() != "application/json"
        ):
            self.respond(400)
            return
        length = int(lengths[0])
        if not 0 < length <= MAX_BODY:
            self.respond(413)
            return
        try:
            body = self.rfile.read(length)
            if len(body) != length:
                raise ValueError("incomplete body")
            gcp = is_gcp_dispatch(body)
        except (ValueError, UnicodeDecodeError, RecursionError, socket.timeout):
            self.respond(400)
            return
        host, port = self.server.gcp_target if gcp else self.server.default_target
        connection = http.client.HTTPConnection(host, port, timeout=30)
        try:
            connection.request(
                "POST",
                DISPATCH_PATH,
                body=body,
                headers={
                    "Authorization": authorizations[0],
                    "Content-Type": content_types[0],
                    "Connection": "close",
                },
            )
            status = connection.getresponse().status
        except (OSError, http.client.HTTPException):
            print("Dispatch gateway could not reach executor", file=sys.stderr, flush=True)
            status = 503
        finally:
            connection.close()
        self.respond(status)


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, default_target, gcp_target):
        super().__init__(address, Handler)
        self.default_target = default_target
        self.gcp_target = gcp_target
        self.slots = threading.BoundedSemaphore(8)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def handle_error(self, request, client_address):
        print("Dispatch gateway request failed", file=sys.stderr, flush=True)


if __name__ == "__main__":
    Server(
        ("0.0.0.0", 8080),
        ("terrakube-executor-service", 8090),
        ("terrakube-gcp-iam-agent", 8090),
    ).serve_forever()
