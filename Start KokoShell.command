#!/bin/bash -p
# Only set the environment for this run. Never change the login shell.
set +x
unset GROQ_API_KEY OPENAI_API_KEY KOKO_PROVIDER
export PYTHONDONTWRITEBYTECODE=1
cd -P -- "$(/usr/bin/dirname "$0")" || exit 1
if [[ ! -t 0 || ! -t 1 ]]; then
    printf 'Please launch KokoShell in Terminal or WezTerm.\n' >&2
    exit 1
fi
if [[ ! -x ./koko.py || ! -x ./with-key || ! -r ./session.bash ]]; then
    printf 'Extract the full ZIP on a Mac and keep all the files together. See START HERE.txt.\n' >&2
    exit 1
fi
if ! command -v python3 >/dev/null || ! python3 -I -S -B -c 'import sys; sys.exit(sys.version_info < (3, 9))'; then
    printf 'KokoShell needs Python 3.9 or newer on this Mac. See START HERE.txt.\n' >&2
    exit 1
fi
printf '\n  KokoShell for Mac\n\n'
printf '%s\n' '  1   Try offline, no key needed' '  2   Groq, with your own key' '  3   OpenAI, with your own key' '  q   Quit' ''
printf '  Start offline to try this question: Where is ./README.md?\n'
printf '  In AI mode, your English requests go to the provider you choose.\n\n'
while IFS= read -r -p 'Choose 1, 2, 3 or q (Enter for offline) > ' mode; do
    case "$mode" in
        1|"") exec ./koko.py ;;
        2) exec ./with-key groq ;;
        3) exec ./with-key openai ;;
        q|Q) exit 0 ;;
        *) printf 'Choose a number or q.\n' ;;
    esac
done
