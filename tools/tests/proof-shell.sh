# The test supplies the registered interpreter for each mock.
set -eu
case "${0##*/}" in
    readlink) printf '%s\n' "$ALIAS" ;;
    sh) echo "unexpected PATH shell" >&2; exit 93 ;;
    python)
        test "$6" = .chrono-harness/verification/proof-python.py
        test "$7" = "$ROLE"
        shift 7
        test "$1" = "$SELECTED" || test "$1" = sh
        exec "$@" ;;
    mktemp) printf '%s\n' stage ;;
    rm) test "$*" = "-rf -- stage" ;;
    verus)
        test "$1" = --no-cheating
        echo "proof failed" >&2
        exit 42 ;;
    *) exit 94 ;;
esac
