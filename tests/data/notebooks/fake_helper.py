"""A stand-in for rig/notebook/helper.py that needs no kernel: it answers
each operation with what the real helper wrote for it, from
kernel_messages.json.  The tests of a run use it (tests/test_notebook_kernel.py).

With FAKE_KERNEL_CHILD set it starts a process that stands for the kernel,
in a session of its own as a kernel is, and says its number when it is ready.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

DATA = json.loads(Path(__file__).with_name("kernel_messages.json").read_text(encoding="utf-8"))


def send(event):
    sys.stdout.write(json.dumps(event) + "\n")
    sys.stdout.flush()


def main():
    child = None
    if os.environ.get("FAKE_KERNEL_CHILD"):
        child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(600)"], start_new_session=True
        )
    if os.environ.get("FAKE_KERNEL_NOTE"):
        # Where it was started, for the test that asks.
        Path(os.environ["FAKE_KERNEL_NOTE"]).write_text(os.getcwd(), encoding="utf-8")

    def emit(events, run=None):
        for event in events:
            event = dict(event)
            if run is not None and "id" in event:
                event["id"] = run
            if event["ev"] == "ready" and child is not None:
                event["pid"] = child.pid
            send(event)

    emit(DATA["start"])
    run, rest = None, []
    for line in sys.stdin:
        request = json.loads(line)
        op = request["op"]
        if op == "execute":
            run = request["id"]
            parts = DATA["runs"].get(request["code"])
            if parts is None:
                send({"ev": "log", "text": "fake helper: no recording of this code\n"})
                send({"ev": "done", "id": run, "status": "error", "count": None})
                continue
            emit(parts[0], run)
            rest = list(parts[1:])
        elif op in ("complete", "inspect"):
            event = "completions" if op == "complete" else "inspection"
            found = [
                ask["answer"]
                for ask in DATA["asks"]
                if (ask["op"], ask["code"], ask["pos"]) == (op, request["code"], request["pos"])
            ]
            if rest and os.environ.get("FAKE_KERNEL_SILENT"):
                continue  # a kernel that runs a cell does not answer until it has run
            send({**found[0], "id": request["id"]} if found else {"ev": event, "id": request["id"], "status": "error"})
        elif op in ("interrupt", "input") and rest:
            emit(rest.pop(0), run)
        elif op == "restart":
            if rest:
                send({"ev": "done", "id": run, "status": "aborted", "count": None})
                rest = []
            emit(DATA["restart"])
        elif op == "shutdown":
            break
    if child is not None:
        child.kill()
    return 0


if __name__ == "__main__":
    sys.exit(main())
