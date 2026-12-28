#!/bin/sh
# Linux. Set SANITIZERS=address,undefined on hosts supporting ASan.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d "${TMPDIR:-/tmp}/ulan-save.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
trap 'exit 1' HUP INT TERM
"${CC:-cc}" -std=gnu11 -g -O1 -Wall -Wextra -pthread -fsanitize="${SANITIZERS:-undefined}" \
    -fno-sanitize-recover=all -Wl,--wrap=fsync -o "$work/test" "$here/test_save_journal.c" "$here/../runtime/save_journal.c"
"$work/test" "$work"
