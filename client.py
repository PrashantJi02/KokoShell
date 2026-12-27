"""Short-lived terminal UI for one request. Only confirmed code goes to stdout.

Bash captures stdout. Input and stderr must be a terminal. This process runs in
the current shell directory and receives neither provider key.
"""
import json
import os
import re
import shlex
import socket
import subprocess
import sys
import termios
import time

# These correspond to the private rcfile's mode transitions. Ordinary Python
# failures (status 1 or 2) must never give unreviewed input to Bash.
AGAIN, BASH, QUIT = 10, 11, 12


def say(text):
    print(text, file=sys.stderr, flush=True)


def prompt(label):
    print(label, file=sys.stderr, end="", flush=True)
    text = sys.stdin.readline()
    if not text:
        raise EOFError
    return text.rstrip("\n")


def exchange(fd, token, text):
    # No captured shell output or serialized environment. Only the local
    # manager gets cwd and HOME for resolving the proposed target.
    packet = [token, text, os.getcwd(), os.environ.get("HOME", "")]
    with socket.socket(fileno=os.dup(fd)) as channel:
        channel.sendall(json.dumps(packet).encode("ascii") + b"\n")
        with channel.makefile("rb") as replies:
            for raw in replies:
                tag, kind, content = json.loads(raw)
                # Ctrl-C can leave an old reply in the channel.
                if tag != token:
                    continue
                if kind == "wait":
                    say(content)
                    continue
                return kind, content
    raise OSError


# Do not inherit GIT_DIR, a custom PATH, overrides, or the provider configuration.
PATCH_ENV = {
    "PATH": "/usr/bin:/bin", "GIT_OPTIONAL_LOCKS": "0", "GIT_NO_LAZY_FETCH": "1",
    "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0",
    "LC_ALL": "C",
}


def check_patch(fd, token, line):
    """Use the approved local argument list directly. No shell or provider output."""
    try:
        # Git reports conflicts on stderr. Keep them local and out of the
        # command substitution that carries ordinary approvals back to Bash.
        with subprocess.Popen(shlex.split(line), env=PATCH_ENV, stdin=subprocess.DEVNULL,
                              stdout=sys.stderr, stderr=subprocess.PIPE) as git:
            for raw in git.stderr:
                detail = raw.rstrip().decode("ascii", errors="backslashreplace")
                if not detail.isprintable():
                    detail = ascii(detail)
                conflict = re.fullmatch(r"error: patch failed: (.+):([0-9]+)", detail)
                if conflict:
                    say(f"  The patch expected different text in {conflict[1]} near line {conflict[2]}.")
                say("  Git: " + detail)
            status = git.wait()
    except OSError:
        say("I couldn't start Git. Check that Git is available on your Mac.")
        status = 127
    if status == 0:
        result = "The patch fits the current project. It would apply cleanly."
    elif status == 1:
        result = ("The patch didn't pass the check. It may be for a different version of this project. "
                  "Git's messages above show where it stopped.")
    else:
        result = ("I couldn't confirm whether the patch fits. "
                  "Check that the file is a valid patch and the project is a Git repository.")
    say(f"\n  {result}\n  No patch was applied. (Exit {status})")
    with socket.socket(fileno=fd) as channel:
        channel.sendall(f"done {token} {status}\n".encode("ascii"))
    return AGAIN


def main(fd):
    if not (sys.stdin.isatty() and sys.stderr.isatty()):
        say("KokoShell needs an interactive terminal.")
        return 1
    say("\n" + ascii(os.getcwd())[1:-1])
    text = prompt("English > ").strip()
    if not text:
        return AGAIN
    if text == "/bash":
        # A paste containing the mode switch and a second line must not feed
        # that line to a newly active Bash prompt.
        termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)
        return BASH
    if text == "/quit":
        return QUIT
    if text.startswith("!"):
        say("For direct commands, type /bash first. No command was run.")
        return AGAIN

    if len(text) > 4096:
        say("Please shorten the request to 4096 characters.")
        return AGAIN
    token = str(time.monotonic_ns())
    kind, content = exchange(fd, token, text)
    if kind not in ("proposal", "patch"):
        say(content)
        return AGAIN
    if (not content or len(content) > 512 or not content.isascii()
            or not content.isprintable() or content != content.strip()):
        say("Cannot safely display this command.")
        return AGAIN
    say("\n  Working directory  " + ascii(os.getcwd())[1:-1])
    label = "Read-only Git check" if kind == "patch" else "Proposed Bash command"
    say("  " + label + "\n\n    " + content + "\n")
    termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)
    try:
        reply = prompt("  Type run to execute, or press Enter to cancel > ")
    except EOFError:
        reply = ""
    if reply != "run":
        say("Cancelled.")
        return AGAIN
    if kind == "patch":
        return check_patch(fd, token, content)
    print(token + ":" + content)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(int(sys.argv[1])))
    except KeyboardInterrupt:
        say("\nCancelled.")
        sys.exit(AGAIN)
    except EOFError:
        sys.exit(QUIT)
    except (OSError, ValueError, TypeError, termios.error):
        say("Session communication failed. Restart KokoShell.")
        sys.exit(1)
