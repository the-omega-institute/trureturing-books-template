"""Read complete stdout writes captured by strace for each original protocol response."""
import hashlib
import json
import re
import sys
from pathlib import Path

trace, receipt = map(Path, sys.argv[1:])
expected = {row.split("\t")[0] for row in (receipt / "judges.tsv").read_text().splitlines()}
results = {}
prefix = ''.join('\\x%02x' % b for b in b'{"evidence":')
for path in trace.glob("stdout.*"):
    with path.open("rb") as stream:
        data = bytearray()
        for line in stream:
            if not line.startswith(b'write(1, "'):
                continue
            if not data and not line.startswith(('write(1, "' + prefix).encode()):
                break
            match = re.fullmatch(rb'write\(1, "((?:\\x[0-9a-f]{2})*)", (\d+)\)\s+= (\d+)\s*', line)
            if match is None:
                raise ValueError(f"unexpected stdout write on {path.name}")
            submitted = bytes.fromhex(match[1].replace(b"\\x", b"").decode("ascii"))
            if len(submitted) != int(match[2]) or int(match[3]) > len(submitted):
                raise ValueError(f"incomplete stdout write on {path.name}")
            data.extend(submitted[:int(match[3])])
        if not data:
            continue
        response = json.loads(data)
        judge = response["judge_id"]
        if judge not in expected or judge in results:
            raise ValueError(f"unexpected responding judge {judge}")
        (receipt / f"scoped-{judge}.json").write_bytes(data)
        results[judge] = {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                          "request_id": response["request_id"], "status": response["status"]}
(receipt / "scoped-stdout.json").write_text(json.dumps(results,indent=2)+"\n")
if not results:
    raise ValueError("no complete judge stdout captured")
