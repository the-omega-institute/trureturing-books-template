"""Controlled Linux child only. No runner/timeout algorithm is implemented here."""
import argparse
import json
import os
from pathlib import Path
import signal
import socket
import sys


def identity(role, nonce):
    raw = Path("/proc/self/stat").read_text()
    fields = raw.rsplit(")", 1)[1].split()
    return dict(role=role, nonce=nonce, pid=os.getpid(), ppid=os.getppid(),
                pgid=os.getpgrp(), sid=os.getsid(0), startTicks=int(fields[19]),
                fds={str(fd): os.readlink(f"/proc/self/fd/{fd}") for fd in (0, 1, 2)})


def save(path, value):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("normal", "wait", "hold-stdout", "hold-stderr", "flood"))
    parser.add_argument("--case-dir", type=Path, required=True)
    parser.add_argument("--nonce", required=True)
    args = parser.parse_args()
    signal.signal(signal.SIGALRM, signal.SIG_DFL)
    signal.setitimer(signal.ITIMER_REAL, 6.0)
    save(args.case_dir / "worker.identity.json", identity("worker", args.nonce))
    os.write(1, b"fixture-stdout-start\n")
    os.write(2, b"fixture-stderr-start\n")
    if args.mode == "normal":
        return 0
    if args.mode == "wait":
        signal.pause()
        return 9
    if args.mode == "flood":
        # Below CommandSpec's512KiB bound, well above the controlled4KiB sink.
        block = b"x" * 8192
        for _ in range(32):
            os.write(1, block)
        return 0
    left, right = socket.socketpair()
    child = os.fork()
    if child == 0:
        left.close()
        os.setsid()
        signal.signal(signal.SIGALRM, signal.SIG_DFL)
        signal.setitimer(signal.ITIMER_REAL, 6.0)
        retain = 1 if args.mode == "hold-stdout" else 2
        null = os.open("/dev/null", os.O_RDWR)
        for fd in (0, 1, 2):
            if fd != retain:
                os.dup2(null, fd)
        if null > 2:
            os.close(null)
        payload = json.dumps(identity("holder", args.nonce)).encode()
        right.sendall(payload + b"\n")
        right.close()
        signal.pause()
        os._exit(9)
    right.close()
    left.settimeout(0.5)
    with left.makefile("rb") as reply:
        payload = reply.readline(4097)
    if not payload.endswith(b"\n") or len(payload) > 4096:
        raise RuntimeError("holder handshake framing invalid")
    left.close()
    holder = json.loads(payload)
    if holder["pid"] != child or holder["nonce"] != args.nonce:
        raise RuntimeError("holder handshake identity mismatch")
    save(args.case_dir / "holder.identity.json", holder)
    # Native runner's direct child exits; the short-lived new session retains one pipe.
    return 0


if __name__ == "__main__":
    sys.exit(main())
