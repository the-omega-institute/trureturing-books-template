#!/bin/sh
set -eu
operation=$1
shift
platform=$(/usr/bin/uname -s)
if [ "$platform" = Linux ]; then
    export PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPYCACHEPREFIX=/dev/null PIP_CONFIG_FILE=/dev/null
    /usr/bin/python3 -I -S -B -X pycache_prefix=/dev/null .chrono-harness/verification/ubuntu-proof-runtime.py "$operation"
elif [ "$platform" = Darwin ] && [ "$operation" != setup-proof ]; then
    exec /opt/homebrew/bin/python3 -I -S -B -X pycache_prefix=/dev/null .chrono-harness/verification/macos-runtime.py "$operation" /bin/sh "$@"
fi
exec /bin/sh "$@"
