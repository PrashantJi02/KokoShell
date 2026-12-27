# KokoShell

KokoShell is a macOS terminal assistant that translates English into Bash using Groq or OpenAI. It keeps the same interactive shell open as you switch between plain English and direct commands.

**Describe what you want at `English >`.** No special keywords or shell commands are needed. With an API key, the selected provider reads your whole request first, including any limits in later sentences. KokoShell checks supported files and folders on your Mac and shows a plain English plan plus the exact command. Only type **`run`** after reading both. Enter or Ctrl-C cancels.

**Privacy.** With AI enabled, every English request goes to the provider, including questions about files, follow-ups and patch checks. Leave out passwords, keys and private information. Local shortcuts like `/help`, direct Bash input and approval answers stay on your Mac. KokoShell never automatically includes command output or local history.

## Start on a Mac

Use a Mac with Python 3.9 or newer and Terminal or WezTerm. Git is needed for patch checks and the full test suite. No Python packages are required.

[Download the source ZIP](https://github.com/PrashantJi02/KokoShell/archive/refs/heads/main.zip) and extract it, or clone this repository.

```sh
git clone https://github.com/PrashantJi02/KokoShell.git
cd KokoShell
./"Start KokoShell.command"
```

If you downloaded the ZIP, double-click **Start KokoShell.command** in the extracted folder. The launcher is unsigned, so macOS may block it. Review the source before running it. Press Enter for offline mode, or select Groq or OpenAI to enter your own key. For a first offline test, ask `Where is ./README.md?` and then `Reveal it in Finder`. Press Enter to cancel the preview. The launcher starts in the extracted folder.

> **Approving a command can change files on your Mac.** Read the entire command. AI explanations can be wrong. If you are unsure, press Enter to cancel. At the direct Bash prompt, commands run immediately.

## Launch manually

Run these commands from the KokoShell folder. To end an existing session, enter `/quit` at the English prompt or `exit` at the Bash prompt.

For Groq with an existing key, use the hidden prompt.

```sh
./with-key groq
```

Wait for `Existing GROQ_API_KEY (hidden) >` before entering the key. Input stays hidden. The launcher supplies it through the environment for this session only. Substitute `openai` for OpenAI. Never enter credentials as a request or shell command. If the chosen key is already exported, use this command instead.

```sh
./koko.py --provider groq
```

For built-in file lookups, patch checks and direct Bash without an AI service, start a fresh session with both keys unset. This leaves your existing shell settings alone.

```sh
( unset OPENAI_API_KEY GROQ_API_KEY; ./koko.py )
```

General English translation needs an available provider. Starting a session makes no API request. KokoShell uses macOS, Python 3.9+ and the installed `/bin/bash`. Patch checks also require Git.

## Check a patch without changing the project

Try either of these at the English prompt, one at a time. Replace the names with your own files.

```text
dry run check if update-v2-abc1234.patch in Downloads applies to sample-project repo
```

```text
Check if the patch file update-v2-abc1234.patch in my Downloads folder applies cleanly to the git repo in my sample-project folder. Only do a dry run check, do not actually apply it or change any files. Show me the result.
```

1. Look for **Read-only Git check**. Confirm the displayed patch and project are the ones you meant. If either is unclear, press Enter. If a name is missing or ambiguous, try a request like `Check "~/Downloads/my update.patch" against "~/My Project"`.
2. Type `run` on the approval line. For recognized checks, KokoShell constructs the Git command itself. It runs only `git apply --check` against the named working tree with a restricted environment. It discards any command proposed by the model for this check. No approval means no Git invocation.
3. A clean result means the patch would fit the current files. A mismatch means you may need a patch for a different version. When Git reports a conflicting file and line, KokoShell explains them in English. Other errors mean the check could not confirm compatibility. No patch is applied in any case.

Give one .patch or .diff file and one Git project root. KokoShell checks specific paths, never scans your drive, and asks when it cannot verify a target. Bare project names are checked in the current and home directories. Use quotes for spaces and direct paths for links. Checks use installed Git and assume a trusted local repository, including its configuration and filters. A check cannot promise that the result will compile or that a later attempt will still work. General model-generated commands do not have this built-in protection. Cancel if any plan or command looks wrong.

## Two explicit modes

| Prompt | What happens |
| --- | --- |
| `English >` | Type a request directly. Even text that looks like a shell command is treated as a request. Blank input stays in English. |
| Confirmation | Only exact lowercase `run` approves. Enter, Ctrl-C or any other answer cancels and keeps you in English. |
| `English >` | Type `/bash` alone to switch to direct commands. Wait for the labeled Bash prompt before typing the next line. |
| `[Bash] ~ $` | Commands **execute immediately**. Use `pwd`, `cd`, `export`, aliases, functions, pipes, Tab completion, history, interactive programs and job control. The directory in the prompt changes as you move. |
| `[Bash] … $` | Type `koko` alone to return to `English >`. The older `ask` command also switches to English and stays there. |
| `English >` | `/recent` shows verified targets, `/forget` clears them and `/help` shows usage. The former `!command` shortcut is disabled. |
| Either mode | `/quit` at `English >`, or `exit` at the Bash prompt, ends KokoShell. Ctrl-D at an empty request or Bash prompt also exits. |

Bash runs what you type at its prompt, even if it looks like English. Check the prompt before entering a request. Switch modes one line at a time. While an approved program is running, it owns the terminal until it exits or is interrupted.

## Example follow-up

This is an illustrative transcript. If you already have a file named `notes`, skip the creation step. Running `touch` on an existing file can change its timestamps.

```text
English > make a file name notes in documents
  AI plan: Create notes in Documents. If it exists, update its timestamp.
  Proposed Bash command

    touch "$HOME/Documents/notes"

  Type run to execute, or press Enter to cancel > run
  The command finished successfully. (Exit 0)

English > open notes name folder
  Please clarify. …/Documents/notes is a file.
  Try "open the file" or "reveal it in Finder", or specify a different folder.
```

The exact provider proposal may vary. In this session, `open the file` and `reveal it in Finder` use the verified absolute path even after changing directories in Bash. Each still needs `run`. If a target is missing, changed or ambiguous, give its exact path and type. In a fresh session, type `reveal ~/Documents/notes in Finder` to locate an existing file without recreating it. Opening an extensionless file depends on macOS file associations.

## Existing items and fresh sessions

At `English >`, try `where is the file report.txt in Documents?` to see its verified type and path locally. Use `open the file report.txt in documents` or `reveal "notes in June.txt" in Documents in Finder` for a proposal. Only `run` executes it. A failed command does not establish a target for `open that folder`.

- An explicit location restricts the lookup to that folder. Common names include Documents, Downloads, Desktop, Music, Movies, Pictures, home and the current directory. You can also give an absolute or home-relative path. Quote a name containing words such as “in”.
- A bare name checks recent targets and exact names in the current directory, home, Documents, Desktop and Downloads. There is no recursive search, directory listing or file-content read. A fresh session can therefore find existing files. Clearing history does not hide those files.
- Multiple matches, missing locations, unsupported targets and file/folder conflicts require clarification. Use a full path to disambiguate. A location question returns information only. A verified lookup or successful local open, reveal or folder change updates what “it” refers to. Cancelling a preview does not select a new item. The last creation is tracked separately. Type `/forget` to clear both. The paths you type go to the selected provider when AI is enabled. Paths discovered by KokoShell stay local.

## What persists and what stays private

- One Bash owns the terminal. Direct commands and ordinary approved proposals share the current directory, variables, exports, aliases, functions and filesystem. The special read-only Git check runs directly without shell aliases or expansion. Other approved lines run in a Bash function, with normal shell expansion and terminal streams. Output and errors go straight to the terminal. KokoShell explains the exit status locally. For general commands the explanation is a status summary. The raw output stays in the terminal. An AI plan can be wrong and a successful exit alone cannot prove the intended effect. A command can change files, run other commands, use the network or exit the shell. Review the whole line.
- Bash inherits the launch environment except provider keys, model settings and selected startup hooks. It uses only the project's private `session.bash` as its interactive startup file. It skips personal profiles and zsh settings. The English mode uses a session-local `PROMPT_COMMAND` hook. Leave it and the `koko` function in place so switching works. Bash history is in memory with its file set to `/dev/null`. Shell state ends at exit and does not change the calling shell. Real files and other external effects remain. Programs you start manage their own data and history.
- `koko.py` holds the provider credentials for this session. It launches one Bash and handles requests on an unnamed local socket pair. A short-lived `client.py` handles each AI prompt and confirmation. There is no listening server, persistent service, login item or change to shell profiles. Both API keys are excluded from the shell and its children. This is a local integration, not isolation from malicious programs running as your user.
- The local manager receives the explicit request, local working directory, home path and completion status for approved proposals. `recent.py` tracks up to eight verified targets of successful simple `touch`, `mkdir`, two-operand `cp` and `mv` proposals. It checks path metadata and file identity, without listing directories or reading contents. It handles simple quoted paths, relative paths, `~` and `$HOME`. It verifies recognized open, Finder reveal and directory-change follow-ups locally. Local proposals require the same confirmation.
- Native Bash commands are outside the tracker. Complex expressions, redirects, globs, symlink targets, arbitrary scripts, alias behavior and general conversation are outside the tracker. Give a full path if unsure. Recognition is conservative and incomplete. A file can also change between review and execution. A successful `touch` may have updated an existing file.
- With a provider enabled, only the **current request text**, fixed instructions, model and response settings are sent. The structured reply identifies the action and includes an English explanation. Confirmed paths, patch checks and their explanations are built locally. There is no automatic transmission of cwd, home, environment variables, shell history, command output, file contents, directory listings or remembered targets. Text you explicitly put in a request, including paths and sensitive information, may be sent. KokoShell does not write request or credential logs. Provider policies and charges apply even if you decline execution.

## Providers and checks

| Selection | Key | Model override | Default model and API |
| --- | --- | --- | --- |
| `groq` | `GROQ_API_KEY` | `GROQ_MODEL` | `openai/gpt-oss-20b` via [Groq Chat Completions](https://console.groq.com/docs/api-reference) |
| `openai` | `OPENAI_API_KEY` | `OPENAI_MODEL` | `gpt-5.4-mini` via [OpenAI Responses](https://developers.openai.com/api/reference/resources/responses/methods/create) with storage disabled |

`--provider` overrides `KOKO_PROVIDER`. If neither is specified, only a Groq key selects Groq. Otherwise OpenAI is the default. There is no automatic failover. The selected key is used only in the matching provider's HTTPS authorization header. Hostname and certificate verification stay enabled, including the macOS `/etc/ssl/cert.pem` fallback for Python builds without default CA paths. Requests have a 30-second socket timeout and no automatic redirects or retries.

Use a model with strict structured outputs. A proposal must be a single printable ASCII line of at most 512 characters. This limits non-English filenames. Incomplete, refused, ambiguous or malformed replies are rejected. Ctrl-C cancels local review. An already submitted remote request may finish before the next request can be handled.

## Troubleshooting a rejected plan

If you see **“Rejected the proposal. Expected short, printable ASCII text.”**, KokoShell stopped before running anything. This check applies to the AI's reply. Even a short question can produce a reply that is too long or contains line breaks or curly quotes.

- Try one request at a time. Include the exact names and locations and ask for a short explanation in plain text. Review the new preview before typing `run`.
- For a Git patch check, you can skip the AI service entirely. Type `/quit` at the English prompt, reopen **Start KokoShell.command**, and press Enter for offline mode. Try `Check ~/Downloads/update.patch against ~/my-project` with your own paths.
- Look for **Read-only Git check** and `apply --check`. If the paths look wrong, press Enter to cancel. A rejected plan tells you nothing about whether a patch fits.

## Verify offline

```sh
# Run from the extracted KokoShell folder
( unset OPENAI_API_KEY GROQ_API_KEY; python3 -B -m unittest discover -s tests -v )
```

The suite uses simulated HTTPS replies, isolated temporary homes, real Bash and private pseudo-terminals. A stand-in for `open` records arguments without launching an app. Both example requests run against temporary projects with real Git, including matches, conflicts and cancellation. The tests also check that invalid plans and commands that would change files cannot replace a recognized dry run. Tests cover English-first startup, shell-like input, mode transitions, the exact Documents file/folder mix-up, approval, state across prompts, interactive input, Ctrl-C, shutdown, credential isolation and the outgoing payload. They do not test live providers, API permissions, actual Finder launches or every interactive application.

## License

Released under the [MIT License](LICENSE).
