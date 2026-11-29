#!/bin/sh
# smoke.sh [SHOTS_DIR]: run the Electron smoke test of the checkout this is
# in, and print one line for the result and a few for each failed check.  The
# log, which is long, goes to a file and is not printed.
set -u
here=$(cd "$(dirname "$0")/../.." && pwd)
python="${RIG_PYTHON:-$(git -C "$here" worktree list --porcelain | awk '/^worktree /{sub(/^worktree /, ""); print; exit}')/.venv/bin/python}"
log=$(mktemp -t rig-smoke.XXXXXX)
cd "$here/frontend" || exit 1
env RIG_PYTHON="$python" PYTHONPATH="$here" ${1:+RIG_SMOKE_SHOTS="$1"} npm run smoke > "$log" 2>&1
status=$?
python3 -I - "$log" <<'PY'
import json, re, sys
found = re.search(r"SMOKE-RESULT (\{.*\})", open(sys.argv[1], errors="replace").read())
if not found:
    print("no result was printed; the log is", sys.argv[1]); sys.exit()
report = json.loads(found.group(1))
print("smoke:", "passed" if report["ok"] else "FAILED", "-", len(report["results"]), "checks; log:", sys.argv[1])
for name in report["failures"]:
    print(name, json.dumps(report["results"].get(name))[:1500])
for name, value in (report["results"].get("stalled") or {}).items():
    print("stalled:", name, "=>", (value if isinstance(value, str) else json.dumps(value))[:1500])
PY
exit $status
