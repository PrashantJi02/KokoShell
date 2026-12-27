"""Local follow-up regression tests. No network or actual user files."""
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest

from recent import Clarify, Recent


class RecentTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.docs = self.home / "Documents"
        self.docs.mkdir()
        self.context = Recent()

    def record(self, command, cwd=None):
        base = str(cwd or self.home)
        pending = self.context.plan(command, base, str(self.home))
        result = subprocess.run(["/bin/bash", "--norc", "-c", command],
                                cwd=base, env={"HOME": str(self.home), "PATH": os.defpath})
        self.assertEqual(result.returncode, 0)
        self.context.finish(pending, result.returncode)

    def ask(self, text, cwd=None):
        return self.context.resolve(text, str(cwd or self.home), str(self.home))

    def test_file_not_folder_despite_changed_directory(self):
        self.record('touch "$HOME/Documents/notes"')
        file = self.docs / "notes"
        self.assertTrue(file.is_file())
        self.assertFalse((self.home / "notes").exists())
        with self.assertRaises(Clarify) as error:
            self.ask("open the notes folder you just made")
        for detail in ("file", "folder", str(file)):
            self.assertIn(detail, str(error.exception))
        self.assertEqual(shlex.split(self.ask("open it")), ["open", str(file)])
        self.assertEqual(shlex.split(self.ask("open the file you just made.")), ["open", str(file)])
        self.assertEqual(shlex.split(self.ask('open "$HOME/Documents/notes"')), ["open", str(file)])
        with self.assertRaisesRegex(Clarify, "file"):
            self.ask("delete the notes folder")
        self.assertEqual(shlex.split(self.ask("open the notes file instead", self.docs)), ["open", str(file)])
        self.assertEqual(shlex.split(self.ask("show it in Finder")), ["open", "-R", str(file)])
        with self.assertRaises(Clarify):
            self.ask("cd into it")

    def test_folders_and_spaces(self):
        self.record('mkdir -p ~/Documents/"big project"')
        folder = str(self.docs / "big project")
        self.assertEqual(shlex.split(self.ask("go to that folder")), ["builtin", "cd", "--", folder])
        self.assertEqual(shlex.split(self.ask('open the folder called "big project"')), ["open", folder])
        with self.assertRaises(Clarify):
            self.ask("open the file")

    def test_plain_english_file_and_mismatched_folder(self):
        self.assertIsNone(self.ask("make a file name notes in documents"))
        self.record('touch "$HOME/Documents/notes"')
        path = str(self.docs / "notes")
        for question in ("open notes name folder", "open folder name notes"):
            with self.subTest(question=question), self.assertRaises(Clarify) as error:
                self.ask(question)
            for detail in (path, "is a file", "folder", "open the file", "reveal it in Finder"):
                self.assertIn(detail, str(error.exception))
        for question in ("open notes name file", "open file name notes",
                         "open the file", "open it"):
            with self.subTest(question=question):
                self.assertEqual(shlex.split(self.ask(question)), ["open", path])
        self.assertEqual(shlex.split(self.ask("reveal it in Finder")), ["open", "-R", path])
        (self.docs / "notes").unlink()
        with self.assertRaisesRegex(Clarify, "unavailable"):
            self.ask("open notes name file")

    def test_name_marker_preserves_literal_names_and_ambiguity(self):
        self.record("mkdir Documents/notes")
        folder = str(self.docs / "notes")
        self.assertEqual(shlex.split(self.ask("open notes name folder")), ["open", folder])
        self.record('mkdir "notes name" "name notes"')
        for question in ("open notes name folder", "open folder name notes"):
            with self.subTest(question=question), self.assertRaisesRegex(Clarify, "Matches include"):
                self.ask(question)
        self.assertEqual(shlex.split(self.ask('open "notes name" folder')),
                         ["open", str(self.home / "notes name")])
        self.assertEqual(shlex.split(self.ask('open folder "name notes"')),
                         ["open", str(self.home / "name notes")])
        self.assertEqual(shlex.split(self.ask('open folder name "notes"')), ["open", folder])

    def test_explicit_paths_checked_locally_without_history(self):
        file = self.docs / "a note"
        file.touch()
        self.assertEqual(shlex.split(self.ask("cd to ~/Documents")), ["builtin", "cd", "--", str(self.docs)])
        self.assertEqual(shlex.split(self.ask(f'open "{file}"')), ["open", str(file)])
        self.assertEqual(shlex.split(self.ask('open "./a note"', self.docs)), ["open", str(file)])
        for text in ('open the folder "~/Documents/a note"', 'cd into "~/Documents/a note"',
                     'open ~/Documents/missing', 'open /~/Documents', 'open notes'):
            with self.subTest(request=text), self.assertRaises(Clarify):
                self.ask(text)
        self.assertNotIn(str(file), self.context.describe())

    def test_ambiguous_paths_require_specificity(self):
        self.record("touch notes", self.docs)
        self.record("touch notes")
        with self.assertRaises(Clarify) as error:
            self.ask("open notes")
        self.assertIn(str(self.docs / "notes"), str(error.exception))
        self.assertEqual(shlex.split(self.ask("open ~/Documents/notes")), ["open", str(self.docs / "notes")])
        self.record("mkdir one two")
        with self.assertRaises(Clarify):
            self.ask("open it")

    def test_failed_declined_unknown_unrelated_and_clear(self):
        # An independently visible file is now discoverable by name. Keep
        # this fixture outside the lookup roots to test history in isolation.
        other = self.home / "other"
        other.mkdir()
        p = self.context.plan("touch abc", str(other), str(self.home))
        (other / "abc").touch()
        with self.assertRaises(Clarify):
            self.ask("open abc")
        self.context.finish(p, 1)
        with self.assertRaises(Clarify):
            self.ask("open the folder you just made")
        self.assertNotIn("abc", self.context.describe())
        self.assertIsNone(self.ask('make a file named "notes" in Documents'))
        self.assertIsNone(self.ask('make a file that says hello'))
        self.record("touch abc")
        self.context.clear()
        with self.assertRaises(Clarify):
            self.ask("open it")

    def test_actual_type_is_verified_and_rechecked(self):
        self.record("touch Documents")
        self.assertIn("folder", self.context.describe())
        self.record("touch item")
        (self.home / "item").unlink()
        with self.assertRaises(Clarify):
            self.ask("open it")
        (self.home / "item").mkdir()
        with self.assertRaises(Clarify):
            self.ask("open item")

    def test_copy_and_move_remember_result(self):
        self.record('touch "a file"')
        self.record('cp "a file" Documents')
        self.assertEqual(shlex.split(self.ask("open it")), ["open", str(self.docs / "a file")])
        self.record('mv "Documents/a file" Documents/renamed')
        self.assertEqual(shlex.split(self.ask("reveal it")), ["open", "-R", str(self.docs / "renamed")])

    def test_shell_literals_and_unsupported_syntax(self):
        name = "his 'notes'; $(touch unexpected)"
        self.record("touch " + shlex.quote(name))
        self.assertEqual(shlex.split(self.ask("open it")), ["open", str(self.home / name)])
        for command in ("touch $(touch unexpected)", "touch x; mkdir other", "touch $UNKNOWN",
                        "touch *", "touch x > log", 'touch "unterminated'):
            self.assertIsNone(self.context.plan(command, str(self.docs), str(self.home)))
        self.assertFalse((self.home / "unexpected").exists())
        self.assertFalse((self.docs / "unexpected").exists())

    def test_bounded_and_local_only(self):
        # Eviction removes history. Avoid a fresh hit in the lookup roots.
        other = self.home / "other"
        other.mkdir()
        for number in range(9):
            self.record(f"touch item-{number}", other)
        self.assertNotIn("item-0", self.context.describe())
        with self.assertRaises(Clarify):
            self.ask("open item-0")
        with self.assertRaises(Clarify):
            self.ask("delete it")

    def test_fresh_named_location_variants_and_types(self):
        path = self.docs / "notes in June.txt"
        path.touch()
        for request in ('open the file "notes in June.txt" in my Documents folder',
                        'open file named "notes in June.txt" from DOCUMENTS',
                        'open "notes in June.txt" inside ~/Documents'):
            with self.subTest(request=request):
                self.assertEqual(shlex.split(self.ask(request)), ["open", str(path)])
        item = self.ask('where is the file "notes in June.txt" in Documents?')
        self.assertEqual((item.path, item.kind), (path, "file"))
        with self.assertRaisesRegex(Clarify, "is a file"):
            self.ask('open folder "notes in June.txt" in Documents')
        folder = self.docs / "actual folder"
        folder.mkdir()
        self.assertEqual(shlex.split(self.ask('cd into "actual folder" in documents')),
                         ["builtin", "cd", "--", str(folder)])
        with self.assertRaisesRegex(Clarify, "is a folder"):
            self.ask('open file "actual folder" in Documents')

    def test_failed_check_clears_pronoun_but_not_verified_paths(self):
        self.record("mkdir earlier")
        (self.docs / "existing").touch()
        pending = self.context.plan("test -d 'existing'", str(self.home), str(self.home))
        self.context.finish(pending, 1)
        with self.assertRaises(Clarify):
            self.ask("open that folder")
        self.assertEqual(shlex.split(self.ask("open the file existing")),
                         ["open", str(self.docs / "existing")])
        self.assertNotIn("existing", self.context.describe())

    def test_missing_or_ambiguous_location_never_falls_back(self):
        (self.home / "result").touch()
        work = self.home / "workspace"
        work.mkdir()
        for base in (work, self.home):
            (base / "archive").mkdir()
            (base / "archive" / "result").touch()
        for request in ("open result in documents", "open result in archive",
                        "open result in unknown", "open result in documents in archive",
                        "open ../result in documents"):
            with self.subTest(request=request), self.assertRaises(Clarify):
                self.ask(request, work)
        self.assertEqual(shlex.split(self.ask("open result in ./archive", work)),
                         ["open", str(work / "archive" / "result")])

    def test_self_contained_requests_are_not_history_references(self):
        self.record("touch earlier")
        for request in (
            "Check if the patch file example.patch in Downloads applies cleanly to the "
            "git repo in my build folder. Only do a dry run check, do not actually "
            "apply it or change any files. Show me the result.",
            "Create a folder called Reports and open it.",
            "List the files in Downloads and sort them by size.",
            "Find all .log files and count them.",
            'Check whether "it.txt" exists in Downloads',
            "Check whether it.txt exists in Downloads",
            "Create a document called 'the file you just made'",
            "Show the files in Documents and sort them by date",
            "Open the Downloads folder and list its contents.",
            "Open the Safari app",
            "Open https://example.com",
        ):
            with self.subTest(request=request):
                self.assertIsNone(self.ask(request))
                self.assertIsNone(self.context.proposed_item)
        for request in ("delete it", "move them to Documents", "rename that folder",
                        "copy the file you just made", "open it and rename it",
                        "delete earlier and list the files"):
            with self.subTest(request=request), self.assertRaises(Clarify):
                self.ask(request)

    def test_sentence_punctuation_quoted_names_and_relative_paths(self):
        for name in ("beta", "beta.", "red and blue", "it"):
            (self.docs / name).touch()
        for request, target in (
            ("open the file beta in Documents.", self.docs / "beta"),
            ('open "beta." in Documents.', self.docs / "beta."),
            ('open "red and blue" in Documents.', self.docs / "red and blue"),
            ('open "it".', self.docs / "it"),
            ("open .", self.docs),
            ("open ..", self.home),
            ("open ../Documents/.", self.docs),
        ):
            with self.subTest(request=request):
                self.assertEqual(shlex.split(self.ask(request, self.docs)), ["open", str(target)])
                self.assertEqual(self.context.proposed_item.path, target)

    def test_verified_lookup_updates_focus_but_not_creation_history(self):
        alpha = self.docs / "alpha"
        beta = self.docs / "beta"
        self.record("touch Documents/alpha")
        beta.touch()
        self.assertEqual(self.ask("Where is the file beta in Documents?").path, beta)
        self.assertIsNone(self.context.proposed_item)
        self.assertEqual(shlex.split(self.ask("open it")), ["open", str(beta)])
        self.assertEqual(shlex.split(self.ask("open the file you just made")), ["open", str(alpha)])
        self.assertNotIn("beta", self.context.describe())
        with self.assertRaises(Clarify):
            self.ask("open beta you just made")
        self.assertIsNone(self.context.proposed_item)
        self.ask("where is beta in Documents?")
        beta.unlink()
        with self.assertRaisesRegex(Clarify, "unavailable"):
            self.ask("open it")

    def test_confirmed_action_updates_focus_cancel_retains_and_failure_clears(self):
        alpha, beta = self.docs / "alpha", self.docs / "beta"
        self.record("touch Documents/alpha")
        beta.touch()
        self.ask("open beta in Documents.")
        self.assertEqual(self.context.proposed_item.path, beta)
        # A cancelled proposal does not complete.
        self.assertEqual(shlex.split(self.ask("open it")), ["open", str(alpha)])
        self.ask("open beta in Documents.")
        self.context.focus(self.context.proposed_item, 0)
        self.assertEqual(shlex.split(self.ask("reveal it in Finder")), ["open", "-R", str(beta)])
        self.assertNotIn("beta", self.context.describe())
        self.context.focus(self.context.proposed_item, 1)
        with self.assertRaises(Clarify):
            self.ask("open it")
        self.assertIsNone(self.context.proposed_item)

    def test_fresh_lookup_is_not_a_creation_or_a_unique_name_forever(self):
        (self.docs / "beta").touch()
        self.ask("Where is beta?")
        self.assertIn(str(self.docs / "beta"), self.ask("open it"))
        with self.assertRaises(Clarify):
            self.ask("open the file you just made")
        (self.home / "beta").touch()
        with self.assertRaisesRegex(Clarify, "Matches include"):
            self.ask("open beta")
        with self.assertRaises(Clarify):
            self.ask("open it")
        self.ask("Where is beta in Documents?")
        self.context.clear()
        with self.assertRaises(Clarify):
            self.ask("open it")

    def test_unclear_new_target_does_not_leave_stale_focus(self):
        for question in ("where is missing in Documents?", "open them", "open the folder beta"):
            with self.subTest(request=question):
                self.record("touch alpha beta")
                self.ask("where is alpha?")
                with self.assertRaises(Clarify):
                    self.ask(question)
                with self.assertRaises(Clarify):
                    self.ask("open it")
