"""Conservative local file references. No shell evaluation or file contents."""
import os
from pathlib import Path
import re
import shlex
import stat
from typing import NamedTuple


class Clarify(Exception):
    """Stop here and ask for a more precise reference."""


class Item(NamedTuple):
    path: Path
    kind: str
    identity: tuple
    action: str


def _words(command, home):
    """A literal subset of Bash. Preserve quoting around HOME and tilde."""
    if not command.isprintable() or len(command) > 4096:
        return []
    words, token, quote, i = [], "", "", 0
    while i < len(command):
        c = command[i]
        i += 1
        if c == quote:
            quote = ""
        elif quote == "'":
            token += c
        elif c == '"' or (c == "'" and not quote):
            quote = c
        elif c == "\\":
            if i == len(command):
                return []
            if quote and command[i] not in '$"\\`':
                token += "\\"
            token += command[i]
            i += 1
        elif c == " " and not quote:
            if token:
                words.append(token)
                token = ""
        elif c == "$" or (c == "~" and not quote and not token):
            prefix = re.match(r'(?:\$\{HOME\}|\$HOME|~)(?=/|"| |$)', command[i-1:])
            if token or not prefix or not os.path.isabs(home):
                return []
            token = home
            i += len(prefix[0]) - 1
        elif c in "`!" or (not quote and c in ";&|<>()?*[]{}#"):
            return []
        else:
            token += c
    if quote:
        return []
    return words + ([token] if token else [])


def _item(path, action):
    # Only inspect metadata on a specific operand. Never scan a directory.
    try:
        info = path.lstat()
        if stat.S_ISREG(info.st_mode):
            kind = "file"
        elif stat.S_ISDIR(info.st_mode):
            kind = "folder"
        else:
            return None  # Includes symlinks, sockets and devices.
        identity = info.st_dev, info.st_ino, getattr(info, "st_birthtime", None)
        return Item(path.resolve(strict=True), kind, identity, action)
    except (OSError, RuntimeError, ValueError):
        return None


_ACTIONS = {"touch", "mkdir", "cp", "mv"}
_QUOTED = re.compile(r"""(?<!\w)(?:"[^"]*"|'[^']*')""")
_CLAUSE = re.compile(r" +(?:and|then|but) +|[.!?,;] +", re.I)
_SUBJECT = re.compile(
    r'["/]|[\w-]\.\w|\b(?:files?|folders?|director(?:y|ies)|patch(?:es)?|'
    r'reports?|images?|photos?|documents|desktop|downloads)\b', re.I)
_REFERENCE = re.compile(
    r"(?<![\w./-])(?P<pronoun>it|those|them)(?![\w/-]|\.\S)"
    r"|\b(?:just made|just created)\b"
    r"|\b(?:that|this|previous|last|same) (?:one|item|file|directory|folder)\b"
    r"|\bthat$"
    r"|\b(?:you|we|I) (?:just )?(?:made|created|moved|copied|touched)\b", re.I)
_VERB = re.compile(
    r"^(?:(?:please|can you|could you|now|then) +)*"
    r"(where is|where's|where can I find|locate|open|reveal|show|cd(?: into| to)?|go (?:to|into)|change directory to)\b *(.*)$", re.I)
_RECENT = re.compile(
    r"\b(?:(?:that|which) +)?(?:(?:you|we|I) +)?(?:just +)?"
    r"(?:made|created|moved|copied|touched)(?: earlier| before)?$", re.I)
_TYPE = r"file|folder|directory"


def _needs_history(clauses):
    """A later 'it' can refer to a subject supplied in the same request."""
    subject = False
    for clause in clauses:
        for match in _REFERENCE.finditer(clause):
            if not (subject and match["pronoun"]):
                return True
        if _SUBJECT.search(clause):
            subject = True
    return False


# English location names are matched case-insensitively. Keep literal filename
# casing intact and let the mounted filesystem decide how to match it.
_COMMON = ("Documents", "Desktop", "Downloads")
_PLACES = {d.casefold(): d for d in _COMMON + ("Music", "Movies", "Pictures")}
_SPLITTER = re.compile(
    r"""(?<!\S)(?:"[^"]*"|'[^']*')(?= |$)|(?P<separator> +(?:in|inside|from|on|under) +)""", re.I)


def _split_location(text):
    """Split outside quoted names. Never turn multiple possible scopes into a guess."""
    matches = [m for m in _SPLITTER.finditer(text) if m.lastgroup == "separator"]
    if not matches:
        return text, None
    if len(matches) != 1:
        raise Clarify("Which location? Quote names containing 'in' or give one full path.")
    split = matches[0]
    return text[:split.start()].strip(), text[split.end():].strip()


def _literal_path(name, cwd, home):
    """Expand only syntactic home prefixes, using the calling Bash's HOME."""
    if name.startswith("/~/"):
        raise Clarify("Use ~/ for your home or give an absolute path.")
    prefix = re.match(r"^(?:~|\$HOME|\$\{HOME\})(?:/|$)", name)
    if prefix:
        path = Path(home) / name[prefix.end():].lstrip("/")
    else:
        path = Path(cwd) / name
    if not path.is_absolute():
        raise Clarify("Please provide an absolute path.")
    return path


def _location(text, cwd, home):
    """An explicit location must resolve to exactly one verified directory."""
    spec = re.sub(r"^(?:the|my) +", "", text, flags=re.I)
    key = re.sub(r" +(?:folder|directory)$", "", spec, flags=re.I).casefold()
    if key in ("here", "current", "this", "working", "current working", "cwd"):
        paths = [Path(cwd)]
    elif key in ("home", "home directory"):
        paths = [Path(home)]
    elif key in _PLACES:
        paths = [Path(home) / _PLACES[key]]
    else:
        quoted = len(spec) >= 2 and spec[0] == spec[-1] and spec[0] in "'\""
        if quoted:
            spec = spec[1:-1]
        if not spec or spec in ("folder", "directory"):
            raise Clarify("Which directory should I check?")
        root, sep, tail = spec.partition("/")
        if sep and not quoted and root.casefold() in _PLACES:
            paths = [Path(home) / _PLACES[root.casefold()] / tail.lstrip("/")]
        elif "/" in spec or spec in (".", "..", "~", "$HOME", "${HOME}"):
            paths = [_literal_path(spec, cwd, home)]
        else:
            paths = [Path(cwd) / spec, Path(home) / spec]
    matches = {}
    for path in paths:
        if path.is_absolute():
            item = _item(path, "check")
            if item:
                matches[item.path] = item
    if not matches:
        raise Clarify(f"I can't verify a folder for {ascii(text)}. Give its exact path.")
    if len(matches) > 1:
        raise Clarify("More than one location matches. Give the full directory path. " +
                      ", ".join(ascii(str(p)) for p in matches))
    item = next(iter(matches.values()))
    if item.kind != "folder":
        raise Clarify(f"{ascii(str(item.path))} is a file. Which folder should I use?")
    return item.path


class Recent:
    """At most eight verified operands. No raw commands or output are stored."""

    def __init__(self):
        self.clear()

    def clear(self):
        self._items = []
        self._last = []
        self._focus = []
        self.proposed_item = None

    def focus(self, item, status):
        """Update 'it' after a local lookup or completed action, never a preview."""
        self.proposed_item = None
        self._focus = [item] if status == 0 and item is not None else []

    def describe(self):
        return "\n".join(f"{i.action} · {i.kind} {ascii(str(i.path))}" for i in self._items) or (
            "No verified recent files or folders in this session.")

    def plan(self, command, cwd, home):
        """Call before running. Return only statically identifiable operands."""
        if not os.path.isabs(cwd):
            return None
        words = _words(command.strip(), home)
        if not words:
            return None
        op = os.path.basename(words[0])
        if op not in _ACTIONS or words[0] not in (op, "/bin/" + op, "/usr/bin/" + op):
            return None
        args = words[1:]
        if op == "mkdir" and args[:1] == ["-p"]:
            args = args[1:]
        if args[:1] == ["--"]:
            args = args[1:]
        elif any(arg.startswith("-") for arg in args):
            return None
        if not 1 <= len(args) <= 8:
            return None
        paths = [Path(cwd) / arg for arg in args]
        if op in ("cp", "mv"):
            if len(paths) != 2:
                return None
            source, dest = paths
            try:
                if dest.is_dir():
                    dest = dest / source.name
            except (OSError, ValueError):
                return None
            paths = [dest]
        return op, paths

    def finish(self, pending, status):
        """Remember actual types only on reported success, never a prediction."""
        # An unrecognized approved command may have created a different
        # target. Keep named history but do not guess a pronoun's referent.
        self._last = []
        self._focus = []
        self.proposed_item = None
        if pending is None:
            return
        op, paths = pending
        if status != 0:
            return
        items = [_item(path, op) for path in paths]
        if any(i is None for i in items):
            return
        for item in items:
            self._items = [item] + [i for i in self._items if i.path != item.path][:7]
            self._last.append(item)
        self._focus = self._last

    def _matches(self, name, names, location, cwd, home, history_only):
        if not name:
            if location is not None:
                raise Clarify("Which item in that location? Give its name or full path.")
            return self._last if history_only else self._focus

        # A supplied location or literal path is a constraint. A missing
        # target there must never trigger a fallback to another directory.
        literal = "/" in name or name in (".", "..", "~", "$HOME", "${HOME}")
        if location is not None:
            if literal or any("/" in n or n in (".", "..") for n in names):
                raise Clarify("Give one full path or a filename and one containing folder.")
            base = _location(location, cwd, home)
            paths = [base / n for n in names]
        elif literal:
            paths = [_literal_path(name, cwd, home)]
        else:
            paths = None

        # Keep old identity metadata for a remembered path. A replacement
        # with the same name must not silently become the remembered object.
        remembered = self._items if history_only else self._items + self._focus
        if paths is not None:
            candidates = {i.path: i for i in remembered if i.path in paths}
        else:
            folded = {n.casefold() for n in names}
            candidates = {i.path: i for i in remembered if i.path.name.casefold() in folded}
            roots = [Path(cwd), Path(home)] + [Path(home) / d for d in _COMMON]
            paths = [base / n for base in roots if base.is_absolute() for n in names]
            if name.casefold() in _PLACES:
                paths.append(Path(home) / _PLACES[name.casefold()])

        if not history_only:
            # Exact operands only. Never enumerate, recurse or read a file.
            for path in dict.fromkeys(paths):
                if path.is_absolute() and path not in candidates:
                    item = _item(path, "check")
                    if item:
                        candidates.setdefault(item.path, item)
        if not candidates and location is not None:
            raise Clarify(f"I can't verify {ascii(name)} in {ascii(str(base))}. Check the name and location.")
        return list(candidates.values())

    def resolve(self, request, cwd, home, application=None):
        """Return an Item for a location question, a command for an action, or None to defer."""
        self.proposed_item = None
        text = request.strip().rstrip("?!").strip()
        # Treat a final period as punctuation except inside quotes or in . and ..
        if text.endswith(".") and len(text) > 1 and text[-2] not in " ./":
            text = text[:-1].rstrip()
        clauses = _CLAUSE.split(_QUOTED.sub('""', text))
        reference = _needs_history(clauses)
        # A compound task isn't a single path. Keep quoted filenames intact.
        verb = _VERB.fullmatch(text) if len(clauses) == 1 else None
        if not verb:
            # A generic suggestion cannot rely on a previous item's location.
            # Only the current request was available to the provider.
            if re.search(r"\b(?:move|copy|rename|edit|remove|delete|read|list)\b", text, re.I):
                for item in self._items + self._focus:
                    if re.search(r"(?<![\w/])" + re.escape(item.path.name) + r"(?![\w/])", text, re.I):
                        raise Clarify(f"Did you mean the {item.kind} {ascii(str(item.path))}? "
                                      "Use the full path for this action.")
            if reference:
                raise Clarify("Which file or folder do you mean? Include its name and location.")
            return None
        action, rest = verb.groups()
        action = action.lower()
        if action == "open" and re.fullmatch(
                r"https?://\S+|(?:the )?(?:app|application|website) +.+|.+ (?:app|application)",
                rest, re.I) and not reference:
            return None
        lookup = action.startswith("where") or action == "locate"
        cd = action.startswith(("go ", "cd", "change "))
        finder = bool(re.search(r"\bin (?:the )?finder$", rest, re.I))
        if action == "show" and not finder and not reference:
            return None  # e.g. "show output" or "show disk space"
        reveal = finder or action in ("reveal", "show")
        rest = re.sub(r"\bin (?:the )?finder$", "", rest, flags=re.I).strip()
        rest = re.sub(r"\s+(?:please|instead)$", "", rest, flags=re.I).strip()
        rest, location = _split_location(rest)
        recent = _RECENT.search(rest)
        if recent:
            rest = rest[:recent.start()].strip()
        rest = re.sub(r"^(?:(?:the|my|this|that|last|recent|actual|same) +)+", "", rest, flags=re.I)
        start = re.match(rf"^({_TYPE})\b(?: (?:named|called))?(?: +|$)", rest, re.I)
        end = re.search(rf" +({_TYPE})$", rest, re.I)
        type_word = start or end
        kind = type_word[1].lower() if type_word else None
        if kind == "directory":
            kind = "folder"
        name = rest[start.end():] if start else rest[:end.start()] if end else rest
        name = name.strip()
        if name.casefold() in ("them", "those"):
            self._focus = []
            raise Clarify("Which item should I use? Give one name and location at a time.")
        if name.casefold() in ("it", "that", "this", "one"):
            name = ""
        # "file name X" and "X name folder" both describe X. For bare
        # filenames, retain the literal reading too. Never silently choose
        # between two remembered targets if "name" could be part of either.
        names = {name}
        if start:
            name = re.sub(r"^name +(?=.)", "", name, flags=re.I)
        elif end and "/" not in name:
            name = re.sub(r" +name$", "", name, flags=re.I)
        if len(name) >= 2 and name[0] == name[-1] and name[0] in "'\"":
            name = name[1:-1]
            names.clear()
        names.add(name)
        try:
            candidates = self._matches(name, names, location, cwd, home, bool(recent))
        except Clarify:
            self._focus = []
            raise
        # Don't let an ambiguous or missing reference fall back to an older
        # item if the next request is just "open it".
        if len(candidates) != 1:
            self._focus = []
        # An app can share a name with a file. Confirm the literal app name
        # before allowing the provider's single-app proposal.
        if (application and action == "open" and not kind and not location and not reference
                and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 -]*", name)):
            args = _words(application, home)
            if (len(args) == 3 and args[:2] in (["open", "-a"], ["/usr/bin/open", "-a"])
                    and args[2].casefold() == name.casefold()
                    and any((Path(base) / (name + ".app")).is_dir()
                            for base in ("/Applications", "/System/Applications"))):
                if candidates:
                    self._focus = []
                    raise Clarify(f"Do you mean the {name} app or an item with the same name? "
                                  "Say 'open the app' with its name, or include the file location.")
                return None
        if not candidates:
            raise Clarify("Which item do you mean? Give a name and location or a full path.")
        if len(candidates) > 1:
            raise Clarify("Which item do you mean? Give the full path. Matches include " +
                          ", ".join(ascii(str(i.path)) for i in candidates))
        item = candidates[0]
        if _item(item.path, item.action) != item:
            self._focus = []
            raise Clarify(f"The previous {item.kind} {ascii(str(item.path))} moved, changed or is unavailable. "
                          "Please confirm the current path and type.")
        if (kind and kind != item.kind) or (cd and item.kind != "folder"):
            if self._focus != [item]:
                self._focus = []
            other = "folder" if item.kind == "file" else "file"
            hint = (f'Try "open the {item.kind}" or "reveal it in Finder", or specify a different {other}.'
                    if self._focus == [item] else f"Give the full path of the {other} you meant.")
            raise Clarify(f"{ascii(str(item.path))} is a {item.kind}. {hint}")
        if lookup:
            self.focus(item, 0)
            return item
        prefix = "builtin cd -- " if cd else "open -R " if reveal else "open "
        proposal = prefix + shlex.quote(str(item.path))
        if len(proposal) > 512 or not proposal.isascii() or not proposal.isprintable():
            raise Clarify("That path cannot be previewed safely. Please use the terminal directly.")
        self.proposed_item = item
        return proposal
