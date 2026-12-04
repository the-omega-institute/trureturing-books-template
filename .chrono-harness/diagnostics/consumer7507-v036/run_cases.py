"""Drive released Rust CLIs. This is an unexecuted Linux-only diagnostic fixture."""
import argparse
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import selectors
import signal
import subprocess
import sys
import time

RUNNER_SHA = "23e8643e58db6dfa31088c1200f91c309c11e3502616e8f59afb00c28cecec61"
JUDGE_SHA = "e46c975f79c843bead30398f63630bcbbb4fd60fd698ee15243ee7ad55377794"
CASE_CAP = 2.25
RECOVERY_CAP = 0.35
TOTAL_CAP = 18.0
RAW_LIMIT = 1024 * 1024


class TotalDeadline(Exception):
    pass


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def save(path, value):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2)
        stream.write("\n")


def proc_identity(pid):
    raw = Path(f"/proc/{pid}/stat").read_text()
    fields = raw.rsplit(")", 1)[1].split()
    return dict(pid=pid, state=fields[0], ppid=int(fields[1]), pgid=int(fields[2]),
                sid=int(fields[3]), startTicks=int(fields[19]))


def fd_snapshot(pid):
    result = []
    try:
        for path in sorted(Path(f"/proc/{pid}/fd").iterdir(), key=lambda p: int(p.name)):
            try:
                result.append(dict(fd=int(path.name), target=os.readlink(path)))
            except FileNotFoundError:
                pass
    except FileNotFoundError:
        pass
    return result


def track(pid, owned):
    if pid <= 1 or pid == os.getpid():
        return
    try:
        identity = proc_identity(pid)
        old = owned.get(pid)
        if old:
            if old["identity"]["startTicks"] != identity["startTicks"]:
                raise RuntimeError("owned PID birth changed")
            return
        descriptor = os.pidfd_open(pid)
        try:
            again = proc_identity(pid)
            if identity["startTicks"] != again["startTicks"]:
                raise RuntimeError("PID changed while opening pidfd")
        except BaseException:
            os.close(descriptor)
            raise
        owned[pid] = dict(identity=identity, pidfd=descriptor)
    except FileNotFoundError:
        return


def track_tree(pid, owned):
    track(pid, owned)
    try:
        children = Path(f"/proc/{pid}/task/{pid}/children").read_text().split()
    except FileNotFoundError:
        return
    for value in children:
        track_tree(int(value), owned)


def track_fixture(case_dir, nonce, owned):
    for path in sorted(case_dir.glob("*.identity.json")):
        value = json.loads(path.read_text())
        if value["nonce"] != nonce or value["role"] not in ("worker", "holder"):
            raise RuntimeError("fixture identity nonce/role mismatch")
        pid = value["pid"]
        try:
            current = proc_identity(pid)
            if current["startTicks"] != value["startTicks"]:
                raise RuntimeError("fixture PID birth mismatch")
            track(pid, owned)
        except FileNotFoundError:
            pass


def snapshot(owned):
    rows = []
    for pid, entry in owned.items():
        try:
            current = proc_identity(pid)
            if current["startTicks"] == entry["identity"]["startTicks"]:
                rows.append(dict(**current, fds=fd_snapshot(pid)))
        except FileNotFoundError:
            pass
    return rows


def kill_exact(entry):
    try:
        signal.pidfd_send_signal(entry["pidfd"], signal.SIGKILL)
    except ProcessLookupError:
        pass


def decode_terminal(kind, raw):
    if kind == "record":
        return json.loads(raw) if raw else None
    if kind == "retained":
        rows = [json.loads(line) for line in raw.splitlines() if line]
        if len(rows) < 2:
            return None
        if rows[0] != {"Ok": {"adopted": False}} or "Ok" not in rows[1]:
            raise RuntimeError("retained setup/execute protocol rejected")
        return rows[1]["Ok"]
    position, terminal, frames = 0, None, []
    streams = {b"O": bytearray(), b"E": bytearray()}
    while len(raw) - position >= 9:
        tag = raw[position:position + 1]
        length = int.from_bytes(raw[position + 1:position + 9], "big")
        if length > RAW_LIMIT:
            raise RuntimeError("native frame exceeds fixture quota")
        if len(raw) - position - 9 < length:
            break
        body = raw[position + 9:position + 9 + length]
        frames.append(tag.decode("ascii"))
        if tag not in (b"O", b"E", b"T"):
            raise RuntimeError("unknown native frame tag")
        if tag in streams:
            streams[tag].extend(body)
        if tag == b"T":
            if terminal is not None:
                raise RuntimeError("duplicate native terminal frame")
            terminal = json.loads(body)
        position += 9 + length
    if terminal is not None and (position != len(raw) or frames[-1] != "T"):
        raise RuntimeError("native terminal frame is not last")
    if terminal is not None:
        for tag, prefix in ((b"O", "stdout"), (b"E", "stderr")):
            if (terminal[prefix + "_size"] != len(streams[tag]) or
                    terminal[prefix + "_sha256"] != hashlib.sha256(streams[tag]).hexdigest()):
                raise RuntimeError("native framed stream size/hash mismatch")
    return terminal


def terminal_available(kind, raw, finished):
    try:
        return decode_terminal(kind, raw)
    except json.JSONDecodeError:
        if finished:
            raise
        return None


def baseline_ok(row):
    terminal = row["terminalBeforeIntervention"]
    return bool(not row["capExceededBeforeIntervention"] and row["rootNativeExitCode"] == 0 and terminal and
        terminal.get("exit_code") == 0 and terminal.get("failure") is None and
        terminal.get("stdout_complete") is True and terminal.get("stderr_complete") is True and
        (row["kind"] == "observed" or terminal.get("owned_work_joined") is True))


def run_case(root, runner, name, mode, kind, nonce, blocked, nested):
    case_dir = root / name
    case_dir.mkdir()
    python = Path(sys.executable).resolve()
    spec = dict(program=str(python), args=["-I", "-S", "-B", "/probe/probe_child.py", mode,
                "--case-dir", str(case_dir), "--nonce", nonce],
                env={"PATH": "/usr/local/bin:/usr/bin:/bin"},
                timeout_seconds=1, output_limit_bytes=512 * 1024)
    expected = digest(python)
    payload = b""
    if nested:
        inner = dict(spec, timeout_seconds=4, expected_sha256=expected)
        payload = json.dumps(inner, separators=(",", ":")).encode() + b"\n"
        spec = dict(program=str(runner), args=["record-command-v1"], env=spec["env"],
                    timeout_seconds=1, output_limit_bytes=512 * 1024)
        expected = RUNNER_SHA
    if kind == "record":
        request = dict(spec, expected_sha256=expected)
        wire = json.dumps(request, separators=(",", ":")).encode() + b"\n" + payload
        argv = [str(runner), "record-command-v1"]
    elif kind == "observed":
        request = dict(command=spec, expected_sha256=expected, timeout={"secs": 1, "nanos": 0})
        wire = json.dumps(request, separators=(",", ":")).encode() + b"\n"
        argv = [str(runner), "observed-command-v1"]
    else:
        request = [
            dict(operation="begin-directory", producer="runtime-repro", path=".chrono-harness/state/originals",
                 reference="runtime-repro:" + nonce, intent={"case": name}, rooted=False),
            dict(operation="execute-retained", path=".chrono-harness/state/originals", command=spec,
                 expected_sha256=expected, member=None),
        ]
        wire = b"".join(json.dumps(row, separators=(",", ":")).encode() + b"\n" for row in request)
        argv = [str(runner), "retained-artifacts-v1"]
    save(case_dir / "request.json", request)
    (case_dir / "stdin.raw").write_bytes(wire)
    start = time.monotonic()
    phases = [dict(phase="case-start", elapsedSeconds=0.0)]
    owned, data, selector = {}, {"stdout": bytearray(), "stderr": bytearray()}, selectors.DefaultSelector()
    process = subprocess.Popen(argv, cwd=case_dir, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, bufsize=0, close_fds=True)
    try:
        baseline = proc_identity(process.pid)
        track(process.pid, owned)
        pipe_size = fcntl.fcntl(process.stdin.fileno(), fcntl.F_GETPIPE_SZ)
        if len(wire) > min(pipe_size, 4096):
            raise RuntimeError("fixture request exceeds empty-pipe atomic bound")
        for label, stream in (("stdout", process.stdout), ("stderr", process.stderr)):
            os.set_blocking(stream.fileno(), False)
            if blocked and label == "stdout":
                fcntl.fcntl(stream.fileno(), fcntl.F_SETPIPE_SZ, 4096)
            if not (blocked and label == "stdout"):
                selector.register(stream, selectors.EVENT_READ, label)
        os.write(process.stdin.fileno(), wire)
        process.stdin.close()
        phases.append(dict(phase="request-sent", elapsedSeconds=time.monotonic() - start))
    except BaseException:
        # Before metadata is established, this exact still-owned Popen child is
        # the only termination target. PID1/container teardown remains final.
        if process.poll() is None:
            process.kill()
        try:
            process.wait(timeout=0.25)
        except subprocess.TimeoutExpired:
            pass
        for entry in owned.values():
            kill_exact(entry)
            os.close(entry["pidfd"])
        for stream in (process.stdin, process.stdout, process.stderr):
            if stream is not None and not stream.closed:
                stream.close()
        selector.close()
        raise

    def pump(deadline):
        while time.monotonic() < deadline:
            if process.poll() is not None and not selector.get_map():
                return
            events = selector.select(max(0, deadline - time.monotonic()))
            if not events:
                return
            for key, _ in events:
                try:
                    body = os.read(key.fileobj.fileno(), 8192)
                except BlockingIOError:
                    continue
                if not body:
                    selector.unregister(key.fileobj)
                else:
                    data[key.data].extend(body)
                    if len(data[key.data]) > RAW_LIMIT:
                        raise RuntimeError("fixture raw-output quota exceeded")

    cap_exceeded = False
    recovery = []
    before, terminal_before, terminal_after, cleanup = [], None, None, False
    cleanup_errors = []
    try:
        pump(start + CASE_CAP)
        track_tree(process.pid, owned)
        track_fixture(case_dir, nonce, owned)
        before = snapshot(owned)
        cap_exceeded = process.poll() is None
        phases.append(dict(phase="case-cap-check", elapsedSeconds=time.monotonic() - start,
                           rootNativeRunning=cap_exceeded))
        if not blocked:
            terminal_before = terminal_available(kind, bytes(data["stdout"]), process.poll() is not None)
        if cap_exceeded:
            phases.append(dict(phase="recovery-begin", elapsedSeconds=time.monotonic() - start))
            # An intervention is explicit evidence, never retroactive bounded success.
            for path in case_dir.glob("holder.identity.json"):
                holder = json.loads(path.read_text())
                entry = owned.get(holder["pid"])
                if entry:
                    kill_exact(entry)
                    recovery.append("killed_exact_fixture_holder_by_pidfd")
            if blocked:
                selector.register(process.stdout, selectors.EVENT_READ, "stdout")
                recovery.append("resumed_reading_deliberately_blocked_native_forward_sink")
            pump(time.monotonic() + RECOVERY_CAP)
            phases.append(dict(phase="recovery-end", elapsedSeconds=time.monotonic() - start,
                               rootNativeRunning=process.poll() is None))
        terminal_after = terminal_available(kind, bytes(data["stdout"]), process.poll() is not None)
        for terminal in (terminal_before, terminal_after):
            if terminal and terminal.get("sha256") != expected:
                raise RuntimeError("native child executable hash differs from request")
    finally:
        phases.append(dict(phase="cleanup-begin", elapsedSeconds=time.monotonic() - start))
        try:
            track_tree(process.pid, owned)
            track_fixture(case_dir, nonce, owned)
        except (OSError, ValueError, RuntimeError) as exc:
            # Keep cleanup independent of a malformed/missing metadata file.
            cleanup_errors.append(type(exc).__name__)
        final_snapshot = snapshot(owned)
        for entry in reversed(list(owned.values())):
            try:
                kill_exact(entry)
            except OSError as exc:
                cleanup_errors.append(type(exc).__name__)
        try:
            process.wait(timeout=0.25)
            cleanup = not cleanup_errors
        except subprocess.TimeoutExpired:
            cleanup = False
        for label, stream in (("stdout", process.stdout), ("stderr", process.stderr)):
            try:
                while True:
                    chunk = os.read(stream.fileno(), 8192)
                    if not chunk:
                        break
                    data[label].extend(chunk)
                    if len(data[label]) > RAW_LIMIT:
                        break
            except BlockingIOError:
                pass
            stream.close()
        selector.close()
        for entry in owned.values():
            os.close(entry["pidfd"])
        for label in data:
            (case_dir / (label + ".raw")).write_bytes(data[label])
        phases.append(dict(phase="cleanup-end", elapsedSeconds=time.monotonic() - start,
                           rootNativeWaitCompleted=cleanup))
    worker_file = case_dir / "worker.identity.json"
    fixture_valid = worker_file.exists()
    if fixture_valid:
        worker = json.loads(worker_file.read_text())
        fixture_valid = worker["role"] == "worker" and worker["nonce"] == nonce
    holder_records = [json.loads(p.read_text()) for p in case_dir.glob("holder.identity.json")]
    holder_ids = [row["pid"] for row in holder_records]
    if mode in ("hold-stdout", "hold-stderr"):
        retained_fd = "1" if mode == "hold-stdout" else "2"
        fixture_valid = fixture_valid and len(holder_records) == 1 and all(
            row["nonce"] == nonce and row["role"] == "holder" and
            row["pid"] == row["pgid"] == row["sid"] and
            row["fds"][retained_fd].startswith("pipe:[") for row in holder_records)
    holder_alive = any(row["pid"] in holder_ids and row["state"] != "Z" and row["fds"] for row in before)
    false_complete = bool(holder_alive and terminal_before and terminal_before.get("failure") is None
        and terminal_before.get("stdout_complete") is True and terminal_before.get("stderr_complete") is True)
    result = dict(case=name, kind=kind, nativeArgv=argv, nativePidIdentity=baseline,
        commandTimeoutSeconds=1, outerCaseCapSeconds=CASE_CAP, phases=phases,
        elapsedSeconds=time.monotonic() - start, capExceededBeforeIntervention=cap_exceeded,
        terminalBeforeIntervention=terminal_before, terminalAfterIntervention=terminal_after,
        recoveryActions=recovery, ownedAtCaseCap=before, ownedBeforeFinalCleanup=final_snapshot,
        rootNativeExitCode=process.returncode, rootNativeWaitCompleted=cleanup,
        cleanupErrors=cleanup_errors, fixtureIdentityValid=fixture_valid,
        holderAliveBeforeIntervention=holder_alive, falseCompleteWithLiveHolder=false_complete,
        streams={key: dict(bytes=len(value), sha256=hashlib.sha256(value).hexdigest()) for key, value in data.items()},
        judgment="OBSERVED_EXCEEDED_CASE_CAP" if cap_exceeded else "OBSERVED_BOUNDED_RETURN",
        overallGateOr7507RootCauseClaim=False)
    save(case_dir / "observation.json", result)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runner", type=Path, required=True)
    parser.add_argument("--judge-ci", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--nonce", required=True)
    parser.add_argument("--manifest-sha", required=True)
    args = parser.parse_args()
    if not sys.platform.startswith("linux") or os.getppid() != 1:
        raise RuntimeError("run only as the direct child of owned docker --init")
    if not hasattr(os, "pidfd_open") or not hasattr(signal, "pidfd_send_signal"):
        raise RuntimeError("native pidfd cleanup provider unavailable")
    if digest(args.runner) != RUNNER_SHA or digest(args.judge_ci) != JUDGE_SHA:
        raise RuntimeError("pinned native binary identity mismatch")
    manifest_path = Path("/probe/manifest.json")
    if digest(manifest_path) != args.manifest_sha:
        raise RuntimeError("reviewed bundle manifest identity mismatch")
    manifest = json.loads(manifest_path.read_text())
    for item in manifest["files"]:
        if digest(Path("/probe") / item["name"]) != item["sha256"]:
            raise RuntimeError("reviewed fixture source changed")
    cases = [
        ("record-normal", "normal", "record", False, False),
        ("retained-normal", "normal", "retained", False, False),
        ("observed-normal", "normal", "observed", False, False),
        ("record-deadline", "wait", "record", False, False),
        ("retained-hold-stdout", "hold-stdout", "retained", False, False),
        ("retained-hold-stderr", "hold-stderr", "retained", False, False),
        ("blocked-forward", "flood", "observed", True, False),
        ("nested-native-cancel", "wait", "record", False, True),
    ]
    def alarm(_signal, _frame):
        raise TotalDeadline("synthetic experiment total18s reached")
    signal.signal(signal.SIGALRM, alarm)
    signal.setitimer(signal.ITIMER_REAL, TOTAL_CAP)
    started, rows, error = time.monotonic(), [], None
    try:
        for name, mode, kind, blocked, nested in cases:
            if time.monotonic() - started > TOTAL_CAP - 3.0:
                raise TotalDeadline("insufficient remaining owned experiment budget")
            rows.append(run_case(args.out, args.runner, name, mode, kind, args.nonce, blocked, nested))
            if len(rows) <= 3 and not baseline_ok(rows[-1]):
                raise RuntimeError("native protocol baseline failed; remaining cases not run")
    except Exception as exc:
        error = dict(type=type(exc).__name__, message=str(exc))
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
    invalid_baseline = len(rows) < 3 or any(not baseline_ok(row) for row in rows[:3])
    exceeded = any(row["capExceededBeforeIntervention"] for row in rows)
    invalid = error is not None or invalid_baseline or any(
        not row["rootNativeWaitCompleted"] or not row["fixtureIdentityValid"] or
        row["falseCompleteWithLiveHolder"] or
        (not row["capExceededBeforeIntervention"] and
         (row["rootNativeExitCode"] != 0 or not row["terminalBeforeIntervention"]))
        for row in rows)
    for row in rows:
        if row["case"] in ("record-deadline", "nested-native-cancel") and not row["capExceededBeforeIntervention"]:
            invalid = invalid or (row["terminalBeforeIntervention"] or {}).get("failure") is None
    exit_code = 2 if invalid else 3 if exceeded else 0
    result = dict(schema="omega.pinned-rust-lifetime.synthetic-observations.v1",
        status="INVALID_OR_INCOMPLETE_FIXTURE" if invalid else
               "LIVENESS_CAP_EXCEEDED_OBSERVED" if exceeded else "ALL_CASES_BOUNDED_OBSERVED",
        exitCode=exit_code, cases=rows, error=error, elapsedSeconds=time.monotonic() - started,
        runnerSha256=RUNNER_SHA, judgeCISha256=JUDGE_SHA, judgeCIExecuted=False,
        nativeEngine="actual official chrono-harness0.1.36 CLI; Python is controller/child only",
        allResultsSynthetic=True, original7507InputsChanged=False,
        actual7507UniqueRootCauseProved=False, registrationOrIntegrationAcceptance=False)
    save(args.out / "experiment.json", result)
    print(json.dumps({key: result[key] for key in ("status", "exitCode", "elapsedSeconds")}), flush=True)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
