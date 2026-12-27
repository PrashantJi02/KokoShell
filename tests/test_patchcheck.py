"""Patch safety tests use a throwaway Git working tree. No network or real user files."""
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest

import patchcheck
from client import PATCH_ENV
from recent import Clarify


NAME = "update-v2-abc1234.patch"
FULL = (f"Check if the patch file {NAME} in my Downloads folder applies cleanly to the git "
        "repo in my sample-project folder. Only do a dry run check, do not actually "
        "apply it or change any files. Show me the result.")
SHORT = f"dry run check if {NAME} in Downloads applies to sample-project repo"
DATA = """diff --git a/example.txt b/example.txt
--- a/example.txt
+++ b/example.txt
@@ -1 +1 @@
-original
+updated
"""


class PatchChecks(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve()
        self.repo = self.home / "sample-project"
        self.patch = self.home / "Downloads" / NAME
        self.patch.parent.mkdir()
        self.patch.write_text(DATA)
        self.work = self.home / "elsewhere"
        self.work.mkdir()
        self.env = dict(HOME=str(self.home), PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin",
                        GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null")
        subprocess.run(["git", "init", "-q", str(self.repo)], env=self.env, cwd=self.home, check=True)
        self.original = self.repo / "example.txt"
        self.original.write_text("original\n")

    def ask(self, request, *hints):
        return patchcheck.plan(request, str(self.work), str(self.home), *hints)

    def test_request_and_natural_variants(self):
        for request in (FULL, SHORT, f"Please test {NAME} from my downloads against ~/sample-project.",
                        SHORT + ". Only check it, don't change anything.",
                        f"Does {NAME} in Downloads fit the sample-project repo without changing anything?",
                        f"Can I apply $HOME/Downloads/{NAME} to the repo in ~/sample-project?",
                        f"Does {self.patch} work with the Git repo at {self.repo}?"):
            with self.subTest(request=request):
                self.assertTrue(patchcheck.is_check(request))
                preview = self.ask(request)
                self.assertEqual(preview, self.ask(request, "~/Downloads/" + NAME, "$HOME/sample-project"))
                self.assertEqual(preview, self.ask(request, NAME, "sample-project"))
                args = shlex.split(preview)
                self.assertEqual(args[-6:], ["-C", str(self.repo), "apply", "--check", "--", str(self.patch)])
                self.assertTrue(os.path.isabs(args[0]))
                self.assertEqual(Path(args[0]).name, "git")
                self.assertEqual(args[1:3], ["-c", "core.fsmonitor=false"])
        self.assertTrue(patchcheck.is_check("apply the patch to the project"))
        self.assertFalse(patchcheck.is_check("Open the file update.patch in Downloads"))
        self.assertFalse(patchcheck.is_check("where is update.patch?"))

    def test_real_dry_run_never_writes_even_when_check_fails(self):
        preview = self.ask(FULL)
        for initial, expected in [("original\n", 0), ("different\n", 1)]:
            self.original.write_text(initial)
            before = {path: path.read_bytes() for path in self.home.rglob("*") if path.is_file()}
            result = subprocess.run(shlex.split(preview), capture_output=True,
                                    cwd=self.work, env=PATCH_ENV)
            self.assertEqual(result.returncode, expected, result.stderr)
            self.assertEqual({p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}, before)

    def test_quoted_names_are_literals(self):
        filename = "a friend's $(touch surprise).diff"
        folder = "Game; touch surprise"
        repo = self.repo.rename(self.home / folder)
        source = self.patch.rename(self.patch.parent / filename)
        preview = self.ask(f'Check "{filename}" from Downloads against the "{folder}" repo')
        self.assertEqual(shlex.split(preview)[-6:], ["-C", str(repo), "apply", "--check", "--", str(source)])
        subprocess.run(shlex.split(preview), cwd=self.work, env=PATCH_ENV, check=True)
        self.assertFalse((self.work / "surprise").exists())

    def test_missing_wrong_ambiguous_or_ungrounded(self):
        (self.home / "Documents").mkdir()
        (self.home / "Documents" / NAME).touch()
        (self.home / "Downloads" / "directory.patch").mkdir()
        (self.home / "Downloads" / "link.patch").symlink_to(self.patch)
        (self.home / "linkrepo").symlink_to(self.repo)
        for args in [(FULL, "~/Documents/" + NAME), (SHORT, NAME, "~/other"),
                     (SHORT, NAME, "~/elsewhere/sample-project"), ("Check a patch", NAME, "sample-project"),
                     (f"Check {NAME} against ~/sample-project",),
                     (f"Check {NAME} in Downloads against ~/elsewhere",),
                     (f"Check {NAME} in Downloads against ~/linkrepo",),
                     (f"Check {NAME} in Downloads or Documents against ~/sample-project",),
                     (f"Check {NAME} in Downloads against ~/sample-project or ~/other",),
                     ("Check ~/Downloads/directory.patch against ~/sample-project",),
                     ("Check ~/Downloads/link.patch against ~/sample-project",),
                     ("Check a.patch and b.patch against ~/sample-project",),
                     ("Check missing.patch against ~/sample-project",)]:
            with self.subTest(args=args), self.assertRaises(Clarify):
                self.ask(*args)
        (self.work / "sample-project").mkdir()
        with self.assertRaisesRegex(Clarify, "more than one"):
            self.ask(SHORT)
        self.patch.unlink()
        with self.assertRaisesRegex(Clarify, "find the patch"):
            self.ask(FULL)


if __name__ == "__main__":
    unittest.main()
