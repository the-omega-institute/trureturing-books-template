#!/bin/sh
set -eu
operation=$1
shift
if [ "$(/usr/bin/uname -s)" = Linux ]; then
    export PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPYCACHEPREFIX=/dev/null PIP_CONFIG_FILE=/dev/null
    /usr/bin/python3 -I -S -B -X pycache_prefix=/dev/null .chrono-harness/verification/native-proof-runtime.py "$operation"
elif [ "$(/usr/bin/uname -s)" = Darwin ] && [ "$operation" != setup-proof ]; then
    python3 -I -S -B .chrono-harness/verification/native-proof-runtime.py "$operation"
fi
exec /bin/sh "$@"
