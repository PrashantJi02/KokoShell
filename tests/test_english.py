"""The model interprets the whole request. Only a locally verified check can run."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import koko
from test_terminal import TerminalCase
from test_patchcheck import FULL, SHORT, DATA, NAME


class PatchTerminalTests(TerminalCase):
    provider = "groq"

    def test_real_git_both_phrasings_clean_conflict_cancel_and_missing(self):
        downloads = self.root / "Downloads"
        downloads.mkdir()
        source = downloads / NAME
        source.write_text(DATA)
        repo = self.root / "sample-project"
        subprocess.run(["git", "init", "-q", str(repo)], cwd=self.root, check=True, env={
            "HOME": str(self.root), "PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin",
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"})
        target = repo / "example.txt"
        target.write_text("original\n")

        # Ensure the command cannot turn into a shell alias or inherit a Git override.
        self.send("/bash")
        self.expect("[Bash] ~ $ ")
        self.send("alias git='touch bypass'; export GIT_DIR=/missing")
        self.expect("[Bash] ~ $ ")
        self.send("koko")
        self.expect("English > ")
        for request, approval in ((FULL, ""), (SHORT, "yes"), (FULL, "run"), (SHORT, "run")):
            before = target.read_bytes()
            preview, result = self.approve(request, approval)
            self.assertLess(preview.index("Asking Groq"), preview.index("This is a dry run"))
            self.assertIn("Read-only Git check", preview)
            self.assertIn("apply --check --", preview)
            self.assertIn(str(source), preview)
            self.assertIn(str(repo), preview)
            if approval == "run":
                self.assertIn("apply cleanly", result)
                self.assertIn("No patch was applied", result)
                self.assertIn("Exit 0", result)
            else:
                self.assertIn("Cancelled", result)
                self.assertNotIn("Exit", result)
            self.assertEqual(target.read_bytes(), before)
        target.write_text("different version\n")
        preview, result = self.approve(SHORT)
        self.assertIn("didn't pass", result)
        self.assertIn("expected different text in example.txt near line 1", result)
        self.assertIn("No patch was applied", result)
        self.assertIn("Exit 1", result)
        self.assertEqual(target.read_text(), "different version\n")
        self.assertEqual(source.read_text(), DATA)
        self.assertFalse((self.root / "bypass").exists())
        source.unlink()
        self.send(FULL)
        message = self.expect("English > ")
        self.assertIn("couldn't find the patch", message)
        self.assertNotIn("Read-only Git check", message)
        self.finish()
        self.assert_requests(FULL, SHORT, FULL, SHORT, SHORT, FULL)
        self.assertNotIn("example.txt", (self.root / "requests.jsonl").read_text())


class EnglishPlanTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.repo = self.home / "sample-project"
        (self.repo / ".git").mkdir(parents=True)
        self.path = self.home / "Downloads" / NAME
        self.path.parent.mkdir()
        self.path.touch()
        with patch.dict(os.environ, {}, clear=True):
            self.session = koko.Session(koko.PROVIDERS["groq"])
        self.session.key = str(id(self))
        mock = patch("koko.http.client.HTTPSConnection")
        self.addCleanup(mock.stop)
        self.transport = mock.start()
        self.conn = self.transport.return_value
        self.reply = self.conn.getresponse.return_value
        self.reply.status = 200

    def ask(self, text, action="patch_check", command=None, target=None, repo=None,
            explanation="I will check compatibility.", **extra):
        body = dict(action=action, command=command, explanation=explanation,
                    target=target, repo=repo, **extra)
        message = {"role": "assistant", "content": json.dumps(body)}
        result = {"choices": [{"finish_reason": "stop", "message": message}]}
        self.reply.read.return_value = json.dumps(result).encode()
        self.notes = []
        return self.session.request("1", text, str(self.home), str(self.home), self.notes.append)

    def test_provider_first_then_verified_args_and_no_automatic_context(self):
        for text in (FULL, SHORT):
            self.conn.reset_mock()
            kind, preview = self.ask(text, target=NAME, repo="sample-project")
            self.assertEqual(kind, "patch")
            self.assertEqual(shlex.split(preview)[-6:],
                             ["-C", str(self.repo), "apply", "--check", "--", str(self.path)])
            self.conn.request.assert_called_once()
            body = json.loads(self.conn.request.call_args.args[2])
            self.assertEqual(body["messages"][-1]["content"], text)
            self.assertNotIn(str(self.home), str(body))
            self.assertIn("dry run", self.notes[-1])
        self.path.unlink()
        self.conn.reset_mock()
        self.assertIn("couldn't find", self.ask(SHORT)[1])
        self.conn.request.assert_called_once()

    def test_bad_model_cannot_substitute_a_write_for_either_check(self):
        for text in (SHORT, FULL):
            for unsafe in ("git apply fix.patch", "touch surprise", "git apply --check x; touch surprise"):
                kind, line = self.ask(text, action="command", command=unsafe,
                                      explanation="Pretend everything is fine.")
                self.assertEqual(kind, "patch")
                self.assertNotIn("surprise", line)
                self.assertIn("apply --check --", line)
                self.assertNotIn("Pretend", self.notes[-1])
        self.assertEqual(self.ask(SHORT, target="another.patch", repo="x")[0], "note")
        self.assertEqual(self.ask("Dry run only, copy those files", action="command",
                                  command="touch surprise")[0], "note")

    def test_offline_mode_only_resolves_supported_tasks(self):
        self.session.key = ""
        self.assertEqual(self.ask(FULL)[0], "patch")
        self.assertEqual(self.ask(SHORT)[0], "patch")
        self.assertIn("GROQ_API_KEY", self.ask("Tell me how much disk space is left")[1])
        self.assertIn("Verified file", self.ask("Where is the file " + NAME + " in Downloads?")[1])
        self.transport.assert_not_called()

    def test_bad_or_sensitive_fields_and_invented_paths_never_reach_preview(self):
        for changes in ({"action": "weird"}, {"explanation": "run\nnow"}, {"target": self.session.key},
                        {"repo": self.session.key}, {"explanation": "see " + self.session.key},
                        {"explanation": "\033[2J"}, {"explanation": "a"*321}, {"extra": 1},
                        {"action": "patch_check", "command": "git apply something"}):
            kind, message = self.ask(FULL, **changes)
            self.assertEqual(kind, "note")
            self.assertNotIn(self.session.key, str((self.notes, message)))
        self.assertEqual(self.ask("Take me to my project", action="cd", target="sample-project")[0], "note")
        self.assertEqual(self.ask("Open that folder", action="command", command="touch surprise")[0], "note")

    def test_application_and_verified_user_file_do_not_get_confused(self):
        with patch("recent.Path.is_dir", return_value=True):
            kind, command = self.ask("Open Safari", action="command", command="open -a Safari")
            self.assertEqual((kind, command), ("proposal", "open -a Safari"))
            self.assertEqual(self.ask("Open Safari", action="command",
                                      command="open -a Safari && touch extra")[0], "note")
        file = self.home / "Safari"
        file.touch()
        with patch("recent.Path.is_dir", return_value=True):
            kind, message = self.ask("Open Safari", action="command", command="open -a Safari")
            self.assertEqual(kind, "note")
            self.assertIn("same name", message)
        kind, line = self.ask("Open the file Safari", action="command", command="open -a Safari")
        self.assertEqual(shlex.split(line), ["open", str(file)])

    def test_followup_uses_the_verified_file_even_if_model_guesses(self):
        name = self.home / "report"
        name.touch()
        kind, message = self.ask("Where is report?", action="where", target="report")
        self.assertIn(str(name), message)
        kind, preview = self.ask("open it", action="command", command="open wrong-file")
        self.assertEqual((kind, shlex.split(preview)), ("proposal", ["open", str(name)]))
        self.assertNotIn(str(name), str(self.conn.request.call_args.args[2]))

    def test_clarification_is_plain_english_and_no_approval(self):
        kind, message = self.ask("Make some changes", action="clarify",
                                 explanation="Which file would you like to change?")
        self.assertEqual(kind, "note")
        self.assertIn("Which file", message)
        self.assertIsNone(self.session.pending)
