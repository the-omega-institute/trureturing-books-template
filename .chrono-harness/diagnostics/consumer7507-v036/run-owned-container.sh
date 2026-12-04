#!/usr/bin/env bash
# PREPARED ONLY. Real Rust native CLI; no model, network, compile or installation.
set -euo pipefail
test "$#" = 5 || { echo 'usage: RUNNER JUDGE_CI BUNDLE NEW_TMP_OUT EXPECTED_MANIFEST_SHA' >&2; exit 2; }
RUNNER=$(realpath -- "$1")
JUDGE=$(realpath -- "$2")
BUNDLE=$(realpath -- "$3")
OUT=$4
EXPECTED=$5
CALLER_UID=$(id -u)
CALLER_GID=$(id -g)
[[ "$CALLER_UID" =~ ^[0-9]+$ && "$CALLER_GID" =~ ^[0-9]+$ ]] || exit 2
IMAGE=docker.io/library/python@sha256:e123d49d13f666b842ae2b925bf30703910481c67c89edc0a6b42e09d2b2168d
test "$(sha256sum -- "$RUNNER" | cut -d' ' -f1)" = 23e8643e58db6dfa31088c1200f91c309c11e3502616e8f59afb00c28cecec61
test "$(sha256sum -- "$JUDGE" | cut -d' ' -f1)" = e46c975f79c843bead30398f63630bcbbb4fd60fd698ee15243ee7ad55377794
test -x "$RUNNER"
test -x "$JUDGE"
test "$(sha256sum -- "$BUNDLE/manifest.json" | cut -d' ' -f1)" = "$EXPECTED"
[[ "$OUT" =~ ^/tmp/omega-lifetime-repro-[A-Za-z0-9_-]+$ ]] || exit 2
[[ "$RUNNER$JUDGE$BUNDLE" != *','* ]] || exit 2
test ! -e "$OUT"
mkdir -m 700 -- "$OUT"
printf 'host_uid=%s\nhost_gid=%s\nrequested_container_uid=%s\nrequested_container_gid=%s\n' \
    "$CALLER_UID" "$CALLER_GID" "$CALLER_UID" "$CALLER_GID" > "$OUT/execution-identity.raw"
NONCE=$(cat /proc/sys/kernel/random/uuid)
NAME=omega-lifetime-repro-$NONCE
printf '%s\n' "$NAME" > "$OUT/owned-container-name.txt"
CLEANED=0
cleanup() {
    test "$CLEANED" = 0 || return 0
    CLEANED=1
    set +e
    OWNER=$(timeout --signal=KILL 1s docker inspect --format '{{ index .Config.Labels "omega.repro.nonce" }}' "$NAME" 2> "$OUT/cleanup-inspect.stderr.raw")
    INSPECT_RC=$?
    printf 'inspect=%s\n' "$INSPECT_RC" > "$OUT/cleanup.status"
    if test "$INSPECT_RC" = 0 && test "$OWNER" = "$NONCE"; then
        timeout --signal=KILL 1s docker kill "$NAME" > "$OUT/cleanup-kill.stdout.raw" 2> "$OUT/cleanup-kill.stderr.raw"
        printf 'kill=%s\n' "$?" >> "$OUT/cleanup.status"
        timeout --signal=KILL 1s docker wait "$NAME" > "$OUT/cleanup-wait.stdout.raw" 2> "$OUT/cleanup-wait.stderr.raw"
        WAIT_RC=$?
        printf 'wait=%s\n' "$WAIT_RC" >> "$OUT/cleanup.status"
        timeout --signal=KILL 1s docker rm "$NAME" > "$OUT/cleanup-rm.stdout.raw" 2> "$OUT/cleanup-rm.stderr.raw"
        RM_RC=$?
        printf 'rm=%s\n' "$RM_RC" >> "$OUT/cleanup.status"
        if test "$WAIT_RC" != 0 || test "$RM_RC" != 0; then
            printf 'cleanup=UNKNOWN_INVALID_EXPERIMENT\n' >> "$OUT/cleanup.status"
        else
            printf 'cleanup=OWNED_CONTAINER_WAITED_AND_REMOVED\n' >> "$OUT/cleanup.status"
        fi
    else
        printf 'cleanup=NO_VERIFIED_OWNED_CONTAINER\n' >> "$OUT/cleanup.status"
    fi
}
trap cleanup EXIT
trap 'exit 143' TERM
trap 'exit 130' INT
# No pull. Missing provider is NOT_RUN, not a package installation opportunity.
timeout --signal=KILL 3s docker image inspect "$IMAGE" \
    --format '{{.Id}} {{.Os}} {{.Architecture}} {{json .RepoDigests}}' \
    > "$OUT/image-identity.raw" 2> "$OUT/image-identity.stderr.raw"
grep -F ' linux amd64 ' "$OUT/image-identity.raw" > /dev/null
timeout --signal=KILL 3s docker create --pull=never --name "$NAME" --label "omega.repro.nonce=$NONCE" \
    --user "${CALLER_UID}:${CALLER_GID}" \
    --init --network none --read-only --memory 256m --memory-swap 256m --pids-limit 48 --cpus 1 \
    --tmpfs /tmp:rw,nosuid,noexec,size=16m \
    --mount "type=bind,src=$RUNNER,dst=/probe-bin/chrono-harness,readonly" \
    --mount "type=bind,src=$JUDGE,dst=/probe-bin/chrono-judge-ci,readonly" \
    --mount "type=bind,src=$BUNDLE,dst=/probe,readonly" \
    --mount "type=bind,src=$OUT,dst=/out" \
    --entrypoint python3 "$IMAGE" -I -S -B /probe/run_cases.py \
    --runner /probe-bin/chrono-harness --judge-ci /probe-bin/chrono-judge-ci \
    --out /out --nonce "$NONCE" --manifest-sha "$EXPECTED" \
    > "$OUT/container-create.stdout.raw" 2> "$OUT/container-create.stderr.raw"
set +e
timeout --signal=TERM --kill-after=1s 20s docker start --attach "$NAME" \
    > "$OUT/container-run.stdout.raw" 2> "$OUT/container-run.stderr.raw"
RC=$?
set -e
printf '%s\n' "$RC" > "$OUT/container-run.exit"
cleanup
if ! grep -Fq 'cleanup=OWNED_CONTAINER_WAITED_AND_REMOVED' "$OUT/cleanup.status"; then exit 2; fi
exit "$RC"
