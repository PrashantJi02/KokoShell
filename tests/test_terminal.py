"""End-to-end, offline checks with a real terminal and real /bin/bash."""

import errno
import json
import os
from pathlib import Path
import pty
import select
import subprocess
import sys
import tempfile
import time
import unittest


class TerminalCase(unittest.TestCase):
    # Exercise the existing default with both keys present, then repeat the same
    # real-shell tests with Groq explicitly selected in the subclass below.
    provider = None

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        (self.root / "sub dir").mkdir()
        (self.root / "Documents").mkdir()
        (self.root / "bin").mkdir()
        # Intercept macOS open in the test only. Do not launch any GUI.
        fake = self.root / "bin" / "open"
        fake.write_text('#!/bin/bash\nprintf "%s\\n" "$@" > "$HOME/opened"\n')
        fake.chmod(0o700)
        self.terminal, slave = pty.openpty()
        # Cleanup is LIFO. Release the PTY before reaping a failed driver.
        self.proc = None
        self.addCleanup(self.cleanup_child)
        self.addCleanup(os.close, self.terminal)
        self.markers = (str(id(self)), str(id(self) + 1))
        env = {"OPENAI_API_KEY": self.markers[0], "GROQ_API_KEY": self.markers[1],
               "PATH": str(self.root / "bin") + ":" + os.defpath, "INPUTRC": "/dev/null",
               "HOME": str(self.root), "TERM": "dumb", "LANG": "en_US.UTF-8"}
        if self.provider:
            env["KOKO_PROVIDER"] = self.provider
        driver = Path(__file__).resolve().with_name("terminal_driver.py")
        try:
            self.proc = subprocess.Popen(
                [sys.executable, "-B", str(driver)], env=env, cwd=self.root,
                stdin=slave, stdout=slave, stderr=slave, start_new_session=True)
        finally:
            os.close(slave)
        self.buffer = b""
        startup = self.expect("English > ")
        self.assertIn("/bash", startup)
        self.assertNotIn("[Bash]", startup)
        self.assertFalse((self.root / "requests.jsonl").exists())

    def cleanup_child(self):
        if self.proc is not None and self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(timeout=3)

    def send(self, line):
        os.write(self.terminal, line.encode() + b"\n")

    def expect(self, prompt):
        end = time.monotonic() + 6
        marker = prompt.encode()
        while marker not in self.buffer:
            if not select.select([self.terminal], [], [], max(0, end-time.monotonic()))[0]:
                self.fail(f"Missing terminal prompt {prompt!r} in {self.buffer!r}")
            try:
                chunk = os.read(self.terminal, 4096)
            except OSError:
                chunk = b""
            if not chunk:
                self.fail("Terminal closed unexpectedly: " + self.buffer.decode(errors="replace"))
            self.buffer += chunk
        part, _, self.buffer = self.buffer.partition(marker)
        for secret in self.markers:
            self.assertNotIn(secret.encode(), part)
        return part.decode(errors="replace")

    def finish(self):
        self.send("/quit")
        self.expect_exit()

    def expect_exit(self):
        # macOS can block process teardown until the terminal's output queue
        # (including the echoed /quit line) has been consumed by the master.
        end = time.monotonic() + 4
        while True:
            remaining = end - time.monotonic()
            if remaining <= 0 or not select.select([self.terminal], [], [], remaining)[0]:
                self.fail("Timed out draining the terminal at exit")
            try:
                chunk = os.read(self.terminal, 4096)
            except OSError as error:
                if error.errno != errno.EIO:  # Some PTY implementations report EOF as EIO.
                    raise
                break
            if not chunk:
                break
            self.buffer += chunk
        for secret in self.markers:
            self.assertNotIn(secret.encode(), self.buffer)
        self.assertEqual(self.proc.wait(timeout=4), 0)

    def approve(self, text, answer="run", prompt="English > "):
        self.send(text)
        preview = self.expect("to cancel > ")
        self.send(answer)
        return preview, self.expect(prompt)

    def assert_requests(self, *expected):
        # Each English turn is sent once. Approval, shell input, local discoveries
        # and the machine's actual paths must stay on this side of the boundary.
        raw = (self.root / "requests.jsonl").read_text()
        for private in (str(self.root), *self.markers):
            self.assertNotIn(private, raw)
        packets = [json.loads(line) for line in raw.splitlines()]
        if self.provider == "groq":
            texts = [packet["messages"][-1]["content"] for packet in packets]
        else:
            texts = [packet["input"] for packet in packets]
        self.assertEqual(texts, list(expected))


class TerminalTests(TerminalCase):
    def test_exact_approval_and_cancel_including_pasted_run(self):
        path = self.root / "koko"
        for answer in ("", "y", "RUN", "run ", "run"):
            self.send('make a file name "koko"\nrun')
            preview = self.expect("to cancel > ")
            self.assertIn("touch 'koko'", preview)
            self.assertFalse(path.exists())
            self.send(answer)
            result = self.expect("English > ")
            if answer != "run":
                self.assertIn("Cancelled.", result)
                self.assertFalse(path.exists())
            else:
                self.assertIn("Exit 0", result)
                self.assertTrue(path.is_file())
        self.finish()

    def test_incomplete_approval_or_invalid_output_cannot_execute(self):
        self.send("bad")
        self.assertIn("Rejected", self.expect("English > "))
        self.assertFalse((self.root / "forbidden").exists())
        self.send('make a file name "koko"')
        self.expect("to cancel > ")
        os.write(self.terminal, b"\x04")
        self.assertIn("Cancelled", self.expect("English > "))
        self.finish()
        self.assertFalse((self.root / "koko").exists())

    def test_status_and_terminal_streams(self):
        self.send("show output")
        self.expect("to cancel > ")
        self.send("run")
        text = self.expect("English > ")
        for expected in ("output-ok", "error-ok", "Exit 7"):
            self.assertIn(expected, text)
        self.finish()

    def test_cwd_local_lines_and_stateful_bash(self):
        self.send("enter subdirectory")
        self.expect("to cancel > ")
        self.send("run")
        self.assertIn("Exit 0", self.expect("English > "))
        keys_absent = 'test -z "${OPENAI_API_KEY+x}${GROQ_API_KEY+x}"'
        self.send("/bash")
        self.assertIn("Commands run immediately", self.expect("[Bash] ~/sub dir $ "))
        self.send(f"{keys_absent} && touch direct")
        self.expect("sub dir $ ")
        self.assertTrue((self.root / "sub dir" / "direct").is_file())
        self.send("export CHECK=ok")
        self.expect("sub dir $ ")
        self.send(f'test "$CHECK" = ok && {keys_absent} && touch interactive')
        self.expect("sub dir $ ")
        self.assertTrue((self.root / "sub dir" / "interactive").is_file())
        self.send("cd ..")
        self.expect("~ $ ")
        self.send("koko")
        self.expect("English > ")
        self.send("!touch returned")
        self.assertIn("/bash", self.expect("English > "))
        self.assertFalse((self.root / "returned").exists())
        self.finish()

    def test_whole_sentence_goes_to_provider_then_explanation_before_approval(self):
        requests = [
            ("List files in Downloads and sort them by size", "largest to smallest", "ls -lS"),
            ("Create a folder called Reports and open it.", "Create the Reports folder", "mkdir Reports"),
        ]
        for question, description, command in requests:
            preview, result = self.approve(question, "")
            self.assertIn(description, preview)
            self.assertIn(command, preview)
            self.assertIn("Cancelled.", result)
            self.assertFalse((self.root / "Reports").exists())
            self.assertFalse((self.root / "opened").exists())
        self.finish()
        self.assert_requests(*(question for question, _, _ in requests))

    def test_followup_uses_new_verified_or_opened_file_instead_of_previous_creation(self):
        beta = self.root / "Documents" / "beta"
        gamma = self.root / "Documents" / "gamma"
        beta.touch()
        gamma.touch()
        self.approve("create file here")
        self.assertTrue((self.root / "local-file").exists())
        lookup = "where is the file beta in Documents?"
        self.send(lookup)
        self.assertIn(str(beta), self.expect("English > "))
        preview, _ = self.approve("open it", "")
        self.assertIn("open " + str(beta), preview)
        self.assertFalse((self.root / "opened").exists())
        self.approve("open the file gamma in Documents.")
        self.assertEqual((self.root / "opened").read_text().strip(), str(gamma))
        self.approve("open the file beta in Documents", "")
        preview, _ = self.approve("reveal it in Finder", "")
        self.assertIn("open -R " + str(gamma), preview)
        self.finish()
        self.assert_requests("create file here", lookup, "open it", "open the file gamma in Documents.",
                             "open the file beta in Documents", "reveal it in Finder")

    def test_first_english_request_and_notes_followups(self):
        # No preliminary command, keyword or mode switch after startup.
        target = self.root / "Documents" / "notes"
        question = "make a file name notes in documents"
        self.send(question)
        preview = self.expect("to cancel > ")
        self.assertIn('touch "$HOME/Documents/notes"', preview)
        self.assertFalse(target.exists())
        self.send("")
        self.assertIn("Cancelled", self.expect("English > "))
        self.assertFalse(target.exists())
        self.send("/recent")
        self.assertIn("No verified", self.expect("English > "))
        self.approve(question)
        self.assertTrue(target.is_file())
        self.assertFalse((self.root / "notes").exists())
        self.send("open notes name folder")
        note = self.expect("English > ")
        for part in ("clarify", str(target), "is a file", "folder"):
            self.assertIn(part, note)
        self.assertNotIn("Proposed Bash command", note)
        self.assertFalse((self.root / "opened").exists())
        self.send("/bash")
        self.expect("[Bash] ~ $ ")
        self.send('cd "sub dir"')
        self.expect("[Bash] ~/sub dir $ ")
        self.send("koko")
        self.expect("English > ")
        preview, _ = self.approve("open notes name file", "cancel")
        self.assertIn("open " + str(target), preview)
        self.assertFalse((self.root / "opened").exists())
        self.approve("open the file")
        self.assertEqual((self.root / "opened").read_text(), str(target) + "\n")
        self.approve("reveal it in Finder")
        self.assertEqual((self.root / "opened").read_text(), "-R\n" + str(target) + "\n")
        self.finish()
        self.assert_requests(question, question, "open notes name folder", "open notes name file",
                             "open the file", "reveal it in Finder")

    def test_existing_file_after_failed_directory_check(self):
        # Simulate an existing item from a previous session in the fake home.
        target = self.root / "Documents" / "notes"
        target.write_text("unchanged")
        launched = self.root / "opened"
        check = "check whether notes exists as a folder"
        preview, status = self.approve(check)
        self.assertIn("test -d 'notes'", preview)
        self.assertIn("Exit 1", status)

        self.send("open that folder")
        note = self.expect("English > ")
        self.assertIn("clarify", note)
        self.assertNotIn("Proposed Bash command", note)

        self.send("where is this notes folder?")
        note = self.expect("English > ")
        self.assertIn(str(target), note)
        self.assertIn("file", note.lower())
        self.assertNotIn("Proposed Bash command", note)

        preview, result = self.approve("open the file notes", "")
        self.assertIn("open " + str(target), preview)
        self.assertIn("Cancelled", result)
        self.assertFalse(launched.exists())

        # An explicit location must override a new same-name file in cwd.
        (self.root / "notes").touch()
        self.send("open the file notes in documents")
        preview = self.expect("to cancel > ")
        self.assertIn("open " + str(target), preview)
        self.assertFalse(launched.exists())
        self.send("run")
        self.assertIn("Exit 0", self.expect("English > "))
        self.assertEqual(launched.read_text().splitlines(), [str(target)])
        self.assertEqual(target.read_text(), "unchanged")
        self.finish()

        self.assert_requests(check, "open that folder", "where is this notes folder?",
                             "open the file notes", "open the file notes in documents")

    def test_fresh_locations_spaces_ambiguity_and_missing_targets(self):
        desktop = self.root / "Desktop"
        desktop.mkdir()
        (self.root / "Downloads").mkdir()
        name = "Project Plan.txt"
        target = self.root / "Documents" / name
        other = desktop / name
        target.touch()
        other.touch()
        launched = self.root / "opened"

        self.send('where is the file "Project Plan.txt" in Documents?')
        note = self.expect("English > ")
        self.assertIn(str(target), note)
        self.assertNotIn(str(other), note)
        self.assertNotIn("Proposed Bash command", note)

        questions = (
            'open the file "Project Plan.txt"',
            'open the file "Project Plan.txt" in Downloads',
            'open the file "Project Plan.txt" in Archive',
            'open the folder "Project Plan.txt" in Documents',
        )
        for question in questions:
            with self.subTest(question=question):
                self.send(question)
                note = self.expect("English > ")
                self.assertIn("clarify", note)
                self.assertNotIn("Proposed Bash command", note)
                self.assertFalse(launched.exists())

        preview, result = self.approve('open the file "Project Plan.txt" in desktop')
        self.assertIn(str(other), preview)
        self.assertNotIn(str(target), preview)
        self.assertIn("Exit 0", result)
        # The stand-in writes one line per argument, so splitting on spaces
        # or opening a different path would fail here.
        self.assertEqual(launched.read_text().splitlines(), [str(other)])
        self.finish()
        self.assert_requests('where is the file "Project Plan.txt" in Documents?', *questions,
                             'open the file "Project Plan.txt" in desktop')

    def test_mode_never_guessed_from_command_like_input_or_blank(self):
        for line in ("", "   ", "/back", "!touch bypass", "/bash touch bypass"):
            self.send(line)
            self.expect("English > ")
        self.assertFalse((self.root / "bypass").exists())
        self.assertFalse((self.root / "requests.jsonl").exists())
        for line in ("touch accidental", "echo request > never-direct", "run"):
            self.approve(line, "no")
        for name in ("accidental", "never-direct", "not-approved"):
            self.assertFalse((self.root / name).exists())
        self.send("/bash\ntouch pasted")
        self.expect("[Bash] ~ $ ")
        self.send("touch explicit")
        self.expect("[Bash] ~ $ ")
        self.assertTrue((self.root / "explicit").exists())
        self.assertFalse((self.root / "pasted").exists())
        self.send("koko")
        self.expect("English > ")
        self.approve("touch accidental", "")
        self.assertFalse((self.root / "accidental").exists())
        self.finish()

    def test_ctrl_c_during_approved_job_preserves_english(self):
        self.send("interrupt job")
        self.expect("to cancel > ")
        self.send("run")
        path = self.root / "approved-input"
        deadline = time.monotonic() + 4
        while not path.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(path.exists())
        os.write(self.terminal, b"\x03")
        self.expect("English > ")
        self.approve("touch accidental", "no")
        self.assertFalse((self.root / "accidental").exists())
        self.finish()

    def test_documents_file_contradiction_reveal_and_ambiguity(self):
        request = 'make a file named "notes" in Documents'
        target = self.root / "Documents" / "notes"
        launched = self.root / "opened"
        preview, status = self.approve(request)
        self.assertIn('touch "$HOME/Documents/notes"', preview)
        self.assertIn("Exit 0", status)
        self.assertTrue(target.is_file())
        self.assertFalse((self.root / "notes").exists())
        self.send("open the notes folder you just made")
        text = self.expect("English > ")
        self.assertIn("clarify", text)
        self.assertIn(str(target), text)
        self.assertIn("is a file", text)
        self.assertNotIn("Proposed Bash", text)
        self.assertFalse(launched.exists())

        # Change directories natively. A later relative open would be incorrect.
        self.send("/bash")
        self.expect("~ $ ")
        self.send('cd "sub dir"')
        self.expect("sub dir $ ")
        self.send("koko")
        self.expect("English > ")
        preview, result = self.approve("open the notes file instead", "")
        self.assertIn("open " + str(target), preview)
        self.assertIn("Cancelled", result)
        self.assertFalse(launched.exists())
        self.approve("open it")
        self.assertEqual(launched.read_text(), str(target) + "\n")
        self.approve("reveal it in Finder")
        self.assertEqual(launched.read_text(), "-R\n" + str(target) + "\n")

        prompts = (request, "open the notes folder you just made", "open the notes file instead",
                   "open it", "reveal it in Finder")
        self.assert_requests(*prompts)
        self.approve("create second")
        self.send("open notes")
        text = self.expect("English > ")
        self.assertIn("clarify", text)
        self.assertIn(str(target), text)
        self.assertIn(str(self.root / "sub dir" / "notes"), text)
        self.send("/forget")
        self.expect("English > ")
        self.send("open it")
        self.assertIn("clarify", self.expect("English > "))
        self.finish()
        self.assert_requests(*prompts, "create second", "open notes", "open it")

    def test_one_real_bash_both_directions_and_no_implicit_transcript(self):
        self.send("/bash")
        self.expect("~ $ ")
        direct = [
            'printf "%s" "$$" > shell-id',
            'LOCAL=kept; export EXPORTED=kept; export PRIVATE=private-env-marker',
            'alias myalias="touch alias-result"',
            'myfn() { printf "%s" "$$" > function-id; }',
            'printf "%s" private-file-marker > private-name-marker',
            'printf "private-direct-marker\\n" | cat',
        ]
        for line in direct:
            self.send(line)
            self.expect("~ $ ")
        self.send('cd "sub dir"')
        self.expect("sub dir $ ")
        self.assertFalse((self.root / "requests.jsonl").exists())
        self.send("koko")
        self.expect("English > ")
        preview, result = self.approve("check state")
        self.assertIn("myfn", preview)
        self.assertIn("Exit 0", result)
        here = self.root / "sub dir"
        self.assertTrue((here / "observed").is_file())
        self.assertEqual((here / "function-id").read_text(), (self.root / "shell-id").read_text())
        self.approve("run a local alias")
        self.assertTrue((here / "alias-result").is_file())
        self.approve("set a variable")
        self.approve("see output")
        self.approve("create file here")
        self.assertTrue((here / "local-file").is_file())
        self.approve("go home")
        self.send("/bash")
        self.expect("~ $ ")
        self.send('/bin/bash -c \'test "$FROM_AI" = from-ai && touch exported\'')
        self.expect("~ $ ")
        self.assertTrue((self.root / "exported").is_file())
        self.send("koko")
        self.expect("English > ")
        self.approve("read literal $(touch should-not-exist)")
        self.assertFalse((self.root / "should-not-exist").exists())
        self.finish()
        body = (self.root / "requests.jsonl").read_text()
        for value in (str(self.root), "sub dir", "private-", "local-file", "from-ai", "myfn", *self.markers):
            self.assertNotIn(value, body)
        self.assertEqual(len([json.loads(line) for line in body.splitlines()]), 7)
        self.assertFalse((self.root / ".bash_history").exists())

    def test_interactive_program_input_job_control_and_interrupt(self):
        self.send("read an answer")
        self.expect("to cancel > ")
        self.send("run")
        self.expect("Answer? ")
        self.send("real input")
        self.expect("English > ")
        self.assertEqual((self.root / "answer").read_text(), "real input")
        self.send("/bash")
        self.expect("~ $ ")
        # Verify that a foreground program has a controlling tty on all streams.
        self.send("test -t 0 && test -t 1 && test -t 2 && [[ $- = *m* ]] && touch has-tty")
        self.expect("~ $ ")
        self.assertTrue((self.root / "has-tty").exists())
        self.send("cat > captured")
        self.send("line from keyboard")
        path = self.root / "captured"
        deadline = time.monotonic() + 4
        while (not path.exists() or not path.stat().st_size) and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(path.read_text(), "line from keyboard\n")
        os.write(self.terminal, b"\x03")
        self.expect("~ $ ")
        self.send('echo "$?" > status')
        self.expect("~ $ ")
        self.assertEqual((self.root / "status").read_text().strip(), "130")
        self.send("koko")
        self.expect("English > ")
        self.approve("show location")
        self.finish()

    def test_decline_and_failure_never_become_targets(self):
        self.approve("create file here", "no")
        self.approve("fail to create")
        self.send("/recent")
        self.assertIn("No verified", self.expect("English > "))
        self.send("open it")
        self.assertIn("clarify", self.expect("English > "))
        self.assertFalse((self.root / "local-file").exists())
        self.finish()


    def test_cancelled_input_does_not_leak_into_next_request(self):
        self.send("create file here")
        self.expect("to cancel > ")
        os.write(self.terminal, b"\x03")
        self.expect("English > ")
        self.assertFalse((self.root / "local-file").exists())
        preview, status = self.approve("show location")
        self.assertIn("pwd", preview)
        self.assertIn("Exit 0", status)
        self.finish()

    def test_exit_during_slow_simulated_request(self):
        self.send("slow request")
        self.expect("for a command...")
        os.write(self.terminal, b"\x03")
        self.expect("English > ")
        self.finish()

    def test_folder_followup_changes_real_shell_directory(self):
        self.approve("make the folder here")
        preview, status = self.approve("go to that folder")
        self.assertIn(str(self.root / "local-folder"), preview)
        self.assertIn("Exit 0", status)
        self.send("/bash")
        self.expect("local-folder $ ")
        self.send("touch native-result")
        self.expect("local-folder $ ")
        self.assertTrue((self.root / "local-folder" / "native-result").exists())
        self.assert_requests("make the folder here", "go to that folder")
        self.send("exit")
        self.expect_exit()


class GroqTerminalTests(TerminalTests):
    provider = "groq"

    def test_truncated_completion_never_reaches_confirmation(self):
        self.send("partial")
        output = self.expect("English > ")
        self.assertNotIn("Proposed Bash command", output)
        self.assertNotIn("touch forbidden", output)
        self.assertFalse((self.root / "forbidden").exists())
        self.finish()
