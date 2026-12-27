# Only this instance of interactive /bin/bash reads this file.
readonly __koko_fd=$KOKO_CHANNEL __koko_python=$KOKO_PYTHON __koko_client=$KOKO_CLIENT
unset KOKO_CHANNEL KOKO_PYTHON KOKO_CLIENT
HISTFILE=/dev/null
set +H
PS1='[Bash] \w \$ '

# The English loop owns input until the client reports an explicit /bash.
# Never treat empty input, interruption or a client failure as a mode switch.
__koko_mode=english
__koko_dialog() {
    local __koko_result __koko_code __koko_id __koko_status
    builtin printf '%s\n' 'English mode · Type a request directly. /bash for commands · /help · /quit'
    while :; do
        if __koko_result=$("$__koko_python" -I -S "$__koko_client" "$__koko_fd"); then
            __koko_id=${__koko_result%%:*}
            __koko_code=${__koko_result#*:}
            if [[ ! $__koko_id =~ ^[1-9][0-9]*$ || $__koko_result != *:* || -z $__koko_code ]]; then
                builtin printf '%s\n' 'Invalid confirmation. Closing KokoShell.' >&2
                exit 1
            fi
            # Only the exact previewed line can arrive here after a typed run.
            # Execute in this shell so state and the foreground TTY are shared.
            if builtin eval -- "$__koko_code"; then
                __koko_status=0
            else
                __koko_status=$?
            fi
            builtin printf 'done %s %s\n' "$__koko_id" "$__koko_status" >&"$__koko_fd" || exit 1
            case $__koko_status in
                0) builtin printf '\n  The command finished successfully. (Exit 0)\n' ;;
                126) builtin printf '\n  This command could not be started. Check permissions. (Exit 126)\n' ;;
                127) builtin printf '\n  A command could not be found. (Exit 127)\n' ;;
                130) builtin printf '\n  Interrupted. (Exit 130)\n' ;;
                *) builtin printf '\n  The command reported a problem. Check the details above. (Exit %s)\n' "$__koko_status" ;;
            esac
        else
            __koko_status=$?
            case $__koko_status in
                10|130) continue ;;  # cancelled, empty, help, clarification or Ctrl-C
                11)
                    __koko_mode=bash
                    builtin printf '%s\n' 'Bash mode · Commands run immediately. Type koko to return to English.'
                    return 0 ;;
                12) exit 0 ;;
                *) builtin printf '%s\n' 'English prompt unavailable. Closing KokoShell.' >&2
                   exit 1 ;;
            esac
        fi
    done
}

# The prompt hook also restores English after Bash interrupts a foreground job.
# In Bash mode readline and job control are entirely native.
__koko_before_prompt() {
    if [[ $__koko_mode == english ]]; then __koko_dialog; fi
}
PROMPT_COMMAND=__koko_before_prompt

koko() {
    if (( $# )); then
        builtin printf '%s\n' 'Type koko alone, then enter your request at English >.' >&2
        return 2
    fi
    __koko_mode=english
}

# Compatibility with the former one-request entry point.
ask() { koko "$@"; }
