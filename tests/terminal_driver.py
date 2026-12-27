"""Run the CLI on a private controlling terminal with a fake transport."""

import fcntl
import json
import os
from pathlib import Path
import sys
import termios
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_koko import response
import koko


def fixture(method, path, body, headers):
    payload = json.loads(body)
    if groq:
        assert path == "/openai/v1/chat/completions"
        request = payload["messages"][-1]["content"]
    else:
        assert path == "/v1/responses"
        request = payload["input"]
    # Assert the complete payload. No local history, cwd, output, directory
    # listing, previous command or environment may appear in the request.
    provider = koko.PROVIDERS["groq" if groq else "openai"]
    assert payload == koko.payload(provider, request, provider.default_model)
    with (root / "requests.jsonl").open("a") as log:
        log.write(json.dumps(payload) + "\n")
    if request == "slow request":
        time.sleep(12)  # much longer than the shutdown deadline
        return
    command = {
        "check whether notes exists as a folder": "test -d 'notes'",
        "make a file name notes in documents": 'touch "$HOME/Documents/notes"',
        "touch accidental": "touch accidental",
        "echo request > never-direct": "echo request > never-direct",
        "run": "touch not-approved",
        "interrupt job": "cat > approved-input",
        'make a file named "notes" in Documents': 'touch "$HOME/Documents/notes"',
        "make the folder here": "mkdir local-folder",
        "create file here": "touch local-file",
        "check state": 'test "$LOCAL" = kept && test "$EXPORTED" = kept && myfn && touch observed',
        "set a variable": "export FROM_AI=from-ai",
        "read an answer": 'read -r -p "Answer? " REPLY && printf "%s" "$REPLY" > answer',
        "fail to create": "touch missing/failed",
        "create second": "touch notes",
        "run a local alias": "myalias",
        "List files in Downloads and sort them by size": 'ls -lS "$HOME/Downloads"',
        "Create a folder called Reports and open it.": 'mkdir Reports && open Reports',
        "show location": "pwd",
        "go home": 'cd "$HOME"',
        "see output": 'echo private-output-marker',
        "read literal $(touch should-not-exist)": "true",
        'make a file name "koko"': "touch 'koko'",
        "show output": "echo output-ok; echo error-ok >&2; (exit 7)",
        "enter subdirectory": 'test -z "${OPENAI_API_KEY+x}${GROQ_API_KEY+x}" && cd "sub dir"',
        "bad": "touch forbidden\nls",
        "partial": "touch forbidden",
    }.get(request)
    if ".patch" in request:
        action = "patch_check"
    elif command is not None:
        action = "command"
    elif request.startswith("where is "):
        action = "where"
    elif request.startswith("open "):
        action = "open"
    elif request.startswith("reveal "):
        action = "reveal"
    elif request == "go to that folder":
        action = "cd"
    else:
        raise AssertionError(f"Missing test fixture for {request!r}")
    explanation = {
        "List files in Downloads and sort them by size": "List your downloads from largest to smallest.",
        "Create a folder called Reports and open it.": "Create the Reports folder and open it.",
    }.get(request, "Review this action before continuing.")
    prefix = {"where": "where is ", "open": "open ", "reveal": "reveal ", "cd": "go to "}.get(action)
    target = request[len(prefix):].rstrip("?.") if prefix else None
    fields = dict(action=action, explanation=explanation, target=target, repo=None)
    if groq:
        reply = {"choices": [{
            "finish_reason": "length" if request == "partial" else "stop",
            "message": {"role": "assistant", "content": json.dumps(dict(command=command, **fields))},
        }]}
    else:
        reply = response(command, **fields)
    connection.getresponse.return_value.read.return_value = json.dumps(reply).encode()


if __name__ == "__main__":
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)
    root = Path.cwd()
    groq = os.environ.get("KOKO_PROVIDER") == "groq"
    with patch("koko.http.client.HTTPSConnection") as https:
        connection = https.return_value
        connection.request.side_effect = fixture
        connection.getresponse.return_value.status = 200
        sys.exit(koko.main())
