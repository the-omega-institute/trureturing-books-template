#!/bin/sh
set -eu
role=$1
shift
case "$role" in
    setup-proof) exec sh "$@" ;;
    copier-install|filemap-inventory|harness-projections)
        exec "${TBOOK_PYTHON:-python3}" -I -S -B -X pycache_prefix=/dev/null \
            .chrono-harness/verification/proof-python.py "$role" sh "$@" ;;
    *) echo "unknown proof operation: $role" >&2; exit 2 ;;
esac
