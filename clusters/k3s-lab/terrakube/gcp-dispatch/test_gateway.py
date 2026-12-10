import contextlib
import http.client
import io
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import gateway


class Backend(BaseHTTPRequestHandler):
    def log_message(self, _format, *args):
        pass

    def do_POST(self):
        self.server.requests.append(
            (self.headers.get("Authorization"), self.rfile.read(int(self.headers["Content-Length"])))
        )
        self.send_response(202)
        self.send_header("Content-Length", "0")
        self.end_headers()


@contextlib.contextmanager
def serving(server):
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


class GatewayTest(unittest.TestCase):
    def setUp(self):
        self.default = ThreadingHTTPServer(("127.0.0.1", 0), Backend)
        self.gcp = ThreadingHTTPServer(("127.0.0.1", 0), Backend)
        self.default.requests = []
        self.gcp.requests = []
        self.gateway = gateway.Server(("127.0.0.1", 0), self.default.server_address, self.gcp.server_address)
        self.stack = contextlib.ExitStack()
        self.stack.enter_context(serving(self.default))
        self.stack.enter_context(serving(self.gcp))
        self.stack.enter_context(serving(self.gateway))
        self.addCleanup(self.stack.close)

    def post(self, payload, headers=None, path=gateway.DISPATCH_PATH):
        connection = http.client.HTTPConnection(*self.gateway.server_address, timeout=5)
        connection.request(
            "POST",
            path,
            body=payload,
            headers=headers or {"Authorization": "Bearer test-only", "Content-Type": "application/json"},
        )
        response = connection.getresponse()
        status = response.status
        response.read()
        connection.close()
        return status

    def test_exact_identity_routes_and_preserves_body_and_token(self):
        body = json.dumps({"organizationId": gateway.ORGANIZATION, "workspaceId": gateway.WORKSPACE}).encode()
        self.assertEqual(self.post(body), 202)
        self.assertEqual(self.gcp.requests, [("Bearer test-only", body)])
        self.assertEqual(self.default.requests, [])

    def test_other_identity_and_nested_fields_use_default(self):
        cases = [
            {"organizationId": "other", "workspaceId": gateway.WORKSPACE},
            {"organizationId": gateway.ORGANIZATION, "workspaceId": "other"},
            {"environmentVariables": {"organizationId": gateway.ORGANIZATION, "workspaceId": gateway.WORKSPACE}},
            {"organizationId": gateway.ORGANIZATION, "workspaceId": ["a2f36acc-6baa-4e08-b976-12373cd9758f"]},
        ]
        for context in cases:
            self.assertEqual(self.post(json.dumps(context).encode()), 202)
        self.assertEqual(len(self.default.requests), len(cases))
        self.assertEqual(self.gcp.requests, [])

    def test_invalid_or_duplicate_json_never_dispatches(self):
        for body in (b"[]", b"{", b'{"x":1,"x":2}', b'{"nested":{"x":1,"x":2}}', b"\xff"):
            self.assertEqual(self.post(body), 400)
        self.assertEqual(self.gcp.requests, [])
        self.assertEqual(self.default.requests, [])

    def test_rejects_bad_headers_path_and_oversize(self):
        self.assertEqual(self.post(b"{}", {"Content-Type": "application/json"}), 400)
        self.assertEqual(self.post(b"{}", path="/other"), 404)
        connection = http.client.HTTPConnection(*self.gateway.server_address, timeout=5)
        connection.putrequest("POST", gateway.DISPATCH_PATH)
        connection.putheader("Authorization", "Bearer test-only")
        connection.putheader("Content-Type", "application/json")
        connection.putheader("Content-Length", str(gateway.MAX_BODY + 1))
        connection.endheaders()
        self.assertEqual(connection.getresponse().status, 413)
        connection.close()
        self.assertEqual(self.gcp.requests, [])
        self.assertEqual(self.default.requests, [])

    def test_request_details_are_not_logged(self):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            self.assertEqual(self.post(b'{"workspaceId":"secret-test-only"}'), 202)
        self.assertNotIn("secret-test-only", stderr.getvalue())
        self.assertNotIn("test-only", stderr.getvalue())

    def test_unreachable_executor_returns_retryable_error_without_credentials(self):
        self.gateway.default_target = ("127.0.0.1", 0)
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            self.assertEqual(self.post(b"{}"), 503)
        self.assertIn("could not reach executor", stderr.getvalue())
        self.assertNotIn("test-only", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
