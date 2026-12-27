"""Offline API contract, validation and entry point tests."""

import contextlib
import io
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
import unittest
from unittest.mock import patch

import koko


def response(command, **fields):
    proposal = dict(action="command", command=command, explanation="This performs the requested step.",
                    target=None, repo=None)
    proposal.update(fields)
    return {
        "status": "completed",
        "output": [
            {"type": "reasoning"},
            {"type": "message", "role": "assistant", "status": "completed",
             "content": [{"type": "output_text", "text": json.dumps(proposal)}]},
        ],
    }


class ApiTests(unittest.TestCase):
    def setUp(self):
        # Inert marker used to detect accidental disclosure. No credential needed.
        self.marker = str(id(self))
        network = patch("koko.http.client.HTTPSConnection")
        self.addCleanup(network.stop)
        self.connect = network.start()
        self.conn = self.connect.return_value
        self.http = self.conn.getresponse.return_value
        self.http.status = 200
        self.http.read.return_value = json.dumps(response("touch 'koko'")).encode()

    def test_request_contract_and_exact_command(self):
        request = 'make a file name "koko"'
        result = koko.propose(request, self.marker, "a-model")
        self.assertEqual(result.command, "touch 'koko'")
        self.connect.assert_called_once()
        self.assertEqual(self.connect.call_args.args, ("api.openai.com",))
        self.assertEqual(self.connect.call_args.kwargs["timeout"], 30)
        context = self.connect.call_args.kwargs["context"]
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)
        method, path, body, headers = self.conn.request.call_args.args
        self.assertEqual((method, path), ("POST", "/v1/responses"))
        self.assertEqual(headers["Authorization"], "Bearer " + self.marker)
        self.assertNotIn(self.marker.encode(), body)
        payload = json.loads(body)
        self.assertEqual(payload["model"], "a-model")
        self.assertEqual(payload["input"], request)
        self.assertFalse(payload["store"])
        self.assertTrue(payload["text"]["format"]["strict"])
        self.conn.close.assert_called_once()

    @unittest.skipUnless(sys.platform == "darwin", "macOS system bundle")
    def test_system_trust_store_when_python_has_no_ca_paths(self):
        with patch.dict(os.environ, {}, clear=True), patch("ssl.get_default_verify_paths") as paths:
            paths.return_value.cafile = paths.return_value.capath = None
            context = koko.tls_context()
            self.assertGreater(context.cert_store_stats()["x509_ca"], 0)
            self.assertTrue(context.check_hostname)
            self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)

    def test_refuses_missing_bad_or_accidentally_pasted_secret(self):
        for request, key, model in [("foo", "", "a"), ("foo", "a\nb", "a"),
                                    (self.marker, self.marker, "a"),
                                    ("foo", self.marker, self.marker)]:
            with self.assertRaises(koko.KokoError):
                koko.propose(request, key, model)
        self.connect.assert_not_called()

    def test_hidden_multiline_or_oversized_command_rejected(self):
        for text in [None, [], 23, "", " ", "\tprintf x", "touch x\necho y",
                     "pwd\r", "pwd\x1b[2J", "ls\x7f", "ls\u202e", "ls\u200d",
                     "ls\x00", "```pwd```", "ls  ", "x" * 513]:
            with self.subTest(text=repr(text)[:20]), self.assertRaises(koko.KokoError):
                koko.decode_reply(json.dumps(response(text)))

    def test_no_execution_on_incomplete_refused_or_malformed_reply(self):
        too_many = response("pwd")
        too_many["output"].append(too_many["output"][1])
        partial = response("pwd")
        partial["output"][1]["status"] = "incomplete"
        refused = response("pwd")
        refused["output"][1]["content"][0] = {"type": "refusal", "refusal": self.marker}
        bad_json = response("pwd")
        bad_json["output"][1]["content"][0]["text"] = "{{"
        for data in [too_many, partial, refused, bad_json, None, [], {},
                     {"status": "completed", "output": []},
                     dict(response("pwd"), status="incomplete")]:
            with self.assertRaises(koko.KokoError) as exc:
                koko.decode_reply(json.dumps(data))
            self.assertNotIn(self.marker, str(exc.exception))

    def test_transport_and_api_errors_never_echo_bodies_or_keys(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            for status in (401, 403, 429, 500, 302):
                self.http.status = status
                self.http.read.return_value = self.marker.encode()
                with self.assertRaises(koko.KokoError) as exc:
                    koko.propose("foo", self.marker, "a")
                self.assertIn(str(status), str(exc.exception))
                self.assertNotIn(self.marker, str(exc.exception))
            self.http.read.assert_not_called()
            self.conn.request.side_effect = TimeoutError(self.marker)
            with self.assertRaises(koko.KokoError) as exc:
                koko.propose("foo", self.marker, "a")
            self.assertNotIn(self.marker, str(exc.exception))
        self.assertEqual("", output.getvalue())

    def test_rejects_reflected_secret_and_large_body(self):
        for body in (json.dumps(response("echo " + self.marker)).encode(),
                     b"x" * (koko.MAX_REPLY + 1)):
            self.http.read.return_value = body
            with self.assertRaises(koko.KokoError) as exc:
                koko.propose("foo", self.marker, "a")
            self.assertNotIn(self.marker, str(exc.exception))

    def test_piped_approval_is_rejected(self):
        cli = Path(koko.__file__).resolve()
        result = subprocess.run([sys.executable, "-B", str(cli)], text=True,
                                input="make a file\nrun\n", capture_output=True,
                                env={"PATH": os.defpath})
        self.assertEqual(result.returncode, 2)
        self.assertIn("terminal", result.stderr)
