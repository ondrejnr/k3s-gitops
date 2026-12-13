import contextlib
import io
import json
from pathlib import Path
import textwrap
import unittest
from unittest.mock import mock_open, patch
from urllib.error import HTTPError


SCRIPT = textwrap.dedent(
    Path(__file__).with_name("event-pruner.yaml").read_text(encoding="utf-8")
    .split("  prune.py: |\n", 1)[1].split("\n---", 1)[0]
)
EVENTS = {
    "items": [
        {"metadata": {
            "namespace": "test", "name": name,
            "creationTimestamp": "2000-01-01T00:00:00Z",
        }}
        for name in ("first", "second")
    ]
}


class EventPrunerTests(unittest.TestCase):
    def run_script(self, responses):
        output = io.StringIO()
        with (
            patch("builtins.open", mock_open(read_data="test-token")),
            patch("ssl.create_default_context"),
            patch("urllib.request.urlopen", side_effect=responses) as urlopen,
            contextlib.redirect_stdout(output),
        ):
            exec(compile(SCRIPT, "event-pruner/prune.py", "exec"), {})
        return output.getvalue(), urlopen

    def test_concurrent_deletion_continues_to_next_event(self):
        output, urlopen = self.run_script([
            io.BytesIO(json.dumps(EVENTS).encode()),
            HTTPError("https://test", 404, "Not Found", {}, None),
            io.BytesIO(b"{}"),
        ])
        self.assertIn("event already removed", output)
        self.assertIn("deleted 1 events", output)
        self.assertEqual(
            [call.args[0].method for call in urlopen.call_args_list],
            ["GET", "DELETE", "DELETE"],
        )

    def test_other_delete_errors_remain_failures(self):
        for code in (403, 429, 500):
            with self.subTest(code=code), self.assertRaises(HTTPError) as error:
                self.run_script([
                    io.BytesIO(json.dumps(EVENTS).encode()),
                    HTTPError("https://test", code, "Failure", {}, None),
                ])
            self.assertEqual(error.exception.code, code)

    def test_list_not_found_remains_failure(self):
        with self.assertRaises(HTTPError):
            self.run_script([HTTPError("https://test", 404, "Not Found", {}, None)])

    def test_delete_timeout_remains_failure(self):
        with self.assertRaises(TimeoutError):
            self.run_script([
                io.BytesIO(json.dumps(EVENTS).encode()), TimeoutError("API timeout"),
            ])


if __name__ == "__main__":
    unittest.main()
