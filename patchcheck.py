"""Build a single Git compatibility check. No provider-supplied command runs here."""

import os
from pathlib import Path
import re
import shlex

from recent import Clarify, _COMMON, _PLACES, _literal_path, _item


def is_check(request):
    """Protect patch operations even if the model misclassifies the request."""
    return bool(re.search(r"\bgit\s+apply\b", request, re.I) or (
        re.search(r"\bpatch(?:es)?\b|\.diff\b", request, re.I) and
        re.search(r"\b(?:check|test|try|dry[ -]?run|verify|validate|apply|applies|applying|"
                  r"fit|fits|compatible|compatibility|cleanly|conflicts?|work|works|install|"
                  r"merge|git|repo|repository)\b", request, re.I)))


_EXAMPLE = 'Try “Check ~/Downloads/update.patch against ~/my-project”. Quote paths with spaces.'
_TOKEN = re.compile(r"""(?<!\S)(?:"([^"]+)"|'([^']+)'|“([^”]+)”|([^\s]+))""")
_LABELS = {"folder", "directory", "repo", "repository", "project"}
_SKIP = _LABELS | {"a", "the", "git", "my", "in", "from", "on", "against", "to",
                   "at", "of", "your", "patch", "file", "for", "with", "or", "and",
                   "called", "named", "located", "inside", "under"}


def _operands(text, repo_hint):
    """Only accept names present in the request. Never probe a model's invented path."""
    words = [m[1] or m[2] or m[3] or (m[4] if m[4] in (".", "..") else m[4].rstrip(".,:?!"))
             for m in _TOKEN.finditer(text)]
    lower = [w.casefold() for w in words]
    patches = [i for i, word in enumerate(lower) if word.endswith((".patch", ".diff"))]
    if len(patches) != 1:
        raise Clarify("I need the name of one .patch or .diff file. " + _EXAMPLE)
    pos = patches[0]
    # Named locations constrain the patch. A bare name must never override one.
    location = None
    after = pos + 1
    if after < len(words) and lower[after] in ("in", "from", "inside", "under", "on"):
        after += 1
        if after < len(words) and lower[after] in ("my", "the"):
            after += 1
        if (after < len(words) and lower[after] not in _SKIP
                and not (after+1 < len(words) and lower[after+1] in ("repo", "repository", "project"))):
            location = after
    if location is None:
        for i in range(pos-1, -1, -1):
            if lower[i] in _PLACES:
                location = i
                break
            if lower[i] not in ("file", "patch", "folder", "named", "called"):
                break

    if location is not None and "or" in lower[max(0, location-1):location+2]:
        raise Clarify("Which folder contains the patch? " + _EXAMPLE)

    names = set()
    hint = Path(repo_hint).name if repo_hint else None
    for i, word in enumerate(words):
        key = lower[i]
        if i in (pos, location) or not word or key in _SKIP:
            continue
        before = lower[i-1] if i else ""
        following = lower[i+1] if i+1 < len(words) else ""
        if key in ("current", "this", "here") and (key == "here" or following in _LABELS):
            names.add(".")
        elif ("/" in word or following in _LABELS or word == hint
              or (before in ("repo", "repository") and not names)
              or before in ("against", "to", "at", "called", "named")
              or (before in ("my", "the") and i > 1 and lower[i-2] in ("to", "against", "in"))):
            names.add(word)
        else:
            continue
        if "or" in (before, following):
            raise Clarify("Please name a single Git project. " + _EXAMPLE)
    if len(names) != 1:
        raise Clarify("Which Git project folder should I check? " + _EXAMPLE)
    return words[pos], words[location] if location is not None else None, names.pop()


def _path(name, cwd, home):
    first, _, tail = name.partition("/")
    if first.casefold() in _PLACES:
        return Path(home) / _PLACES[first.casefold()] / tail.lstrip("/")
    return _literal_path(name, cwd, home)


def _verified(name, hint, cwd, home, folder=False, location=None):
    """Verify exactly named targets by metadata, without scanning the filesystem."""
    if location:
        if "/" in name:
            raise Clarify("Give just one location for the patch file. " + _EXAMPLE)
        base = _verified(location, None, cwd, home, folder=True)
        paths = [base / name]
    elif "/" in name or name in (".", "~", "$HOME", "${HOME}") or name.casefold() in _PLACES:
        paths = [_path(name, cwd, home)]
    else:
        roots = [Path(cwd), Path(home)]
        if not folder:
            roots += [Path(home) / common for common in _COMMON]
        paths = [base / name for base in roots]

    matches = {}
    for path in paths:
        if not path.is_absolute() or ".." in path.parts or path.is_symlink():
            raise Clarify("Use the direct path without links or '..'. " + _EXAMPLE)
        item = _item(path, "check")
        if item:
            if item.path != path and any(p.is_symlink() for p in path.parents):
                raise Clarify("Use the real folder path instead of a link. " + _EXAMPLE)
            matches[item.path] = item.kind
    if not matches:
        label = "folder" if folder else "patch file"
        raise Clarify(f"I couldn't find the {label} {ascii(str(paths[0]) if len(paths) == 1 else name)}. "
                      "Check the spelling and location, then try again.")
    if len(matches) > 1:
        raise Clarify(f"I found more than one match for {ascii(name)}. " + _EXAMPLE)
    path, kind = matches.popitem()
    if kind != ("folder" if folder else "file"):
        raise Clarify(f"{ascii(str(path))} is a {kind}. " + _EXAMPLE)
    if hint and hint != name:
        suggested = _path(hint, cwd, home) if "/" in hint else None
        if (suggested is not None and suggested != path) or (suggested is None and hint != path.name):
            raise Clarify("The suggested path differs from your request. " + _EXAMPLE)
    return path


def plan(request, cwd, home, patch=None, repo=None):
    """Return a quoted, fixed dry run. The terminal still requires explicit approval."""
    filename, location, project = _operands(request, repo)
    source = _verified(filename, patch, cwd, home, location=location)
    target = _verified(project, repo, cwd, home, folder=True)
    if not _item(target / ".git", "check"):
        raise Clarify(f"I couldn't verify a Git project in {ascii(str(target))}. "
                      "Please give the project's top-level folder.")
    git = next((p for p in ("/opt/homebrew/bin/git", "/usr/local/bin/git", "/usr/bin/git")
                if os.path.isfile(p) and os.access(p, os.X_OK)), None)
    if not git:
        raise Clarify("Git is unavailable on this Mac. I can't check the patch here.")
    command = shlex.join([git, "-c", "core.fsmonitor=false", "-C", str(target),
                          "apply", "--check", "--", str(source)])
    if len(command) > 512 or not command.isascii() or not command.isprintable():
        raise Clarify("I can't preview those paths safely. I need shorter, plain ASCII paths.")
    return command
