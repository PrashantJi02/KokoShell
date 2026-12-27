"""Groq contract, provider selection and isolated local launcher checks."""
import contextlib
import io
import json
import os
from pathlib import Path
import pty
import select
import ssl
import subprocess
import tempfile
import termios
import time
import unittest
from unittest.mock import patch

import koko


GROQ = koko.PROVIDERS["groq"]
OPENAI = koko.PROVIDERS["openai"]
LAUNCH = Path(koko.__file__).with_name("with-key")


def completion(command="touch 'koko'", finish="stop", **fields):
    message = {"role": "assistant", "content": json.dumps({
        "action": "command", "command": command, "target": None, "repo": None,
        "explanation": "This creates the file or updates its timestamp."})}
    message.update(fields)
    return {"choices": [{"finish_reason": finish, "message": message}]}


class GroqTests(unittest.TestCase):
    def setUp(self):
        # Inert process-local markers. Never read actual credentials in tests.
        self.groq, self.other = str(id(self)), str(id(self)+1)
        transport = patch("koko.http.client.HTTPSConnection")
        self.addCleanup(transport.stop)
        self.https = transport.start()
        self.conn = self.https.return_value
        self.reply = self.conn.getresponse.return_value
        self.reply.status = 200
        self.reply.read.return_value = json.dumps(completion()).encode()

    def ask(self, text="create koko", model=GROQ.default_model):
        return koko.propose(text, self.groq, model, provider=GROQ, other_key=self.other)

    def test_groq_chat_request_and_tls(self):
        self.assertEqual(self.ask().command, "touch 'koko'")
        self.https.assert_called_once()
        self.assertEqual(self.https.call_args.args, ("api.groq.com",))
        context = self.https.call_args.kwargs["context"]
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        method, path, body, headers = self.conn.request.call_args.args
        self.assertEqual((method, path), ("POST", "/openai/v1/chat/completions"))
        self.assertEqual(headers, {"Authorization": "Bearer " + self.groq,
                                  "Content-Type": "application/json"})
        for marker in (self.groq, self.other):
            self.assertNotIn(marker.encode(), body)
        data = json.loads(body)
        self.assertEqual(data["model"], "openai/gpt-oss-20b")
        self.assertEqual(data["messages"], [{"role": "system", "content": koko.INSTRUCTIONS},
                                            {"role": "user", "content": "create koko"}])
        self.assertNotIn("tools", data)
        self.assertNotIn("input", data)
        self.assertFalse(data["stream"])
        self.assertGreater(data["max_completion_tokens"], 0)
        fmt = data["response_format"]
        self.assertEqual(fmt["type"], "json_schema")
        self.assertTrue(fmt["json_schema"]["strict"])
        schema = fmt["json_schema"]["schema"]
        self.assertEqual(set(schema["required"]), {"command", "action", "explanation", "target", "repo"})
        self.assertIn("patch_check", schema["properties"]["action"]["enum"])
        self.assertFalse(schema["additionalProperties"])
        self.conn.close.assert_called_once()

    def test_selection_and_precedence(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertIs(koko.select_provider([]), OPENAI)
            os.environ["GROQ_API_KEY"] = self.groq
            self.assertIs(koko.select_provider([]), GROQ)
            os.environ["OPENAI_API_KEY"] = self.other
            self.assertIs(koko.select_provider([]), OPENAI)
            os.environ["KOKO_PROVIDER"] = "groq"
            self.assertIs(koko.select_provider([]), GROQ)
            self.assertIs(koko.select_provider(["--provider", "openai"]), OPENAI)
            os.environ["KOKO_PROVIDER"] = self.other
            with self.assertRaises(koko.KokoError) as exc:
                koko.select_provider([])
            self.assertNotIn(self.other, str(exc.exception))
            for args in (["--provider"], ["--provider", "wrong"], ["--yes"]):
                with self.assertRaises(koko.KokoError):
                    koko.select_provider(args)
        self.https.assert_not_called()

    def cli(self, env):
        out = io.StringIO()

        def simulate_shell(session):
            kind, result = session.request("1", "create koko", "/tmp", "/tmp")
            self.assertNotIn("GROQ_API_KEY", os.environ)
            self.assertNotIn("OPENAI_API_KEY", os.environ)
            if kind == "proposal":
                self.assertEqual(result, "touch 'koko'")
                print("Cancelled.")
            else:
                print(result)
            return 0

        with patch.dict(os.environ, env, clear=True), patch("sys.argv", ["koko.py", "--provider", "groq"]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), \
                patch.object(koko.sys.stdin, "isatty", return_value=True), \
                patch.object(out, "isatty", return_value=True), \
                patch("koko.run_shell", side_effect=simulate_shell):
            self.assertEqual(koko.main(), 0)
        return out.getvalue()

    def test_explicit_groq_uses_only_selected_key_and_model(self):
        text = self.cli({"OPENAI_API_KEY": self.other, "GROQ_API_KEY": self.groq,
                         "GROQ_MODEL": "openai/gpt-oss-120b", "OPENAI_MODEL": "ignored"})
        self.assertIn("Groq", text)
        self.assertIn("Cancelled.", text)
        for marker in (self.groq, self.other):
            self.assertNotIn(marker, text)
        _, _, body, headers = self.conn.request.call_args.args
        self.assertEqual(headers["Authorization"], "Bearer " + self.groq)
        self.assertEqual(json.loads(body)["model"], "openai/gpt-oss-120b")

    def test_missing_selected_key_never_falls_back(self):
        text = self.cli({"OPENAI_API_KEY": self.other})
        self.assertIn("Set GROQ_API_KEY", text)
        self.assertNotIn(self.other, text)
        self.https.assert_not_called()

    def test_rejects_model_injection_and_either_credential(self):
        for model in ("", "/bad", "a//b", "a?b", "a\nb", self.groq, self.other):
            with self.assertRaises(koko.KokoError):
                self.ask(model=model)
        for marker in (self.groq, self.other):
            with self.assertRaises(koko.KokoError):
                self.ask(text="echo " + marker)
            with self.assertRaises(koko.KokoError):
                koko.propose(marker, self.other, OPENAI.default_model, other_key=self.groq)
        self.https.assert_not_called()
        for marker in (self.groq, self.other):
            self.reply.read.return_value = json.dumps(completion("echo " + marker)).encode()
            with self.assertRaises(koko.KokoError) as exc:
                self.ask()
            self.assertNotIn(marker, str(exc.exception))

    def test_invalid_responses_fail_closed(self):
        one = completion()["choices"][0]
        invalid = [
            {}, [], None, {"choices": []}, {"choices": [one, one]}, {"choices": [None]},
            dict(completion(), error={"message": self.groq}),
            completion(role="user"), completion(finish="length"), completion(finish="tool_calls"),
            completion(tool_calls=[{}]), completion(function_call={"name": "test"}),
            completion(refusal=self.other), completion(content=None), completion(content="pwd"),
            completion(content='{"command":"pwd","command":"ls"}'),
            completion(content='{"command":"pwd","extra":true}'),
            completion(None), completion("pwd\nls"), completion("ls\x1b[2J"),
            completion("ls\u202e"), completion("x" * 513), completion(" pwd"),
        ]
        for data in invalid:
            with self.assertRaises(koko.KokoError) as exc:
                koko.decode_reply(json.dumps(data), GROQ)
            for marker in (self.groq, self.other):
                self.assertNotIn(marker, str(exc.exception))

    def test_errors_never_echo_raw_text_retry_or_redirect(self):
        for count, status in enumerate([301, 400, 401, 403, 404, 429, 500], 1):
            self.reply.status = status
            self.reply.read.return_value = self.groq.encode()
            with self.assertRaises(koko.KokoError) as exc:
                self.ask()
            self.assertEqual(self.https.call_count, count)
            self.assertIn(f"Groq returned HTTP {status}", str(exc.exception))
            self.assertNotIn(self.groq, str(exc.exception))
        self.reply.read.assert_not_called()
        self.conn.request.side_effect = ssl.SSLError(self.groq)
        with self.assertRaises(koko.KokoError) as exc:
            self.ask()
        self.assertNotIn(self.groq, str(exc.exception))
        self.assertEqual(self.conn.close.call_count, 8)


class LauncherTests(unittest.TestCase):
    def test_noninteractive_input_rejected(self):
        result = subprocess.run([LAUNCH, "groq"], env={"PATH": os.defpath},
                                input=b"\n", capture_output=True)
        self.assertEqual(result.returncode, 2)

    def test_hidden_prompt_for_each_provider_without_translation(self):
        # No natural-language request is entered here. Exercise only the
        # launcher, child environment check and local exit on a private PTY.
        for provider in ("groq", "openai"):
            with self.subTest(provider=provider):
                self.check_launcher(provider)

    def check_launcher(self, provider):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        master, slave = pty.openpty()
        marker = str(id(self)).encode()
        transcript = bytearray()
        proc = None

        def expect(target):
            deadline = time.monotonic() + 6
            while target not in transcript:
                if not select.select([master], [], [], max(0, deadline-time.monotonic()))[0]:
                    self.fail("Hidden launcher did not reach the expected prompt")
                chunk = os.read(master, 4096)
                self.assertTrue(chunk)
                transcript.extend(chunk)
                self.assertNotIn(marker, transcript)

        try:
            proc = subprocess.Popen([LAUNCH, provider], env={"PATH": os.defpath, "TERM": "dumb",
                                    "HOME": str(Path(scratch.name).resolve()), "INPUTRC": "/dev/null"}, cwd=scratch.name,
                                    stdin=slave, stdout=slave, stderr=slave, start_new_session=True)
            expect(provider.upper().encode() + b"_API_KEY (hidden) > ")
            deadline = time.monotonic() + 2
            while termios.tcgetattr(slave)[3] & termios.ECHO and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertFalse(termios.tcgetattr(slave)[3] & termios.ECHO)
            os.write(master, marker + b"\n")
            expect(b"English > ")
            self.assertIn(b"English mode", transcript)
            self.assertNotIn(b"offline", transcript)
            self.assertTrue(termios.tcgetattr(slave)[3] & termios.ECHO)
            transcript.clear()
            os.write(master, b"/bash\n")
            expect(b"[Bash] ~ $ ")
            os.close(slave)
            slave = None
            transcript.clear()
            os.write(master, b'test -z "${OPENAI_API_KEY+x}${GROQ_API_KEY+x}" && echo isolated-ok\n')
            expect(b"\r\nisolated-ok\r\n")
            expect(b" $ ")
            os.write(master, b"exit\n")
            # Drain to EOF before wait() so macOS can tear down the PTY.
            while select.select([master], [], [], 4)[0]:
                chunk = os.read(master, 4096)
                if not chunk:
                    break
                transcript.extend(chunk)
            self.assertNotIn(marker, transcript)
            self.assertEqual(proc.wait(timeout=4), 0)
        finally:
            if slave is not None:
                os.close(slave)
            os.close(master)
            if proc is not None and proc.poll() is None:
                proc.kill()
                proc.wait(timeout=4)
