"""Agents: a vendor's own agent program, spoken to in the Agent Client
Protocol (doc/ACP.md).

Rig starts the program as a child process and exchanges JSON messages with
it, one to a line.  Rig calls no model and holds no login.

    lines.py     one JSON message to a line
    jsonrpc.py   requests, answers and notifications
    acp.py       the ACP methods, as typed calls and records
    profiles.py  which agents there are, and how each is started
    find.py      where a program is, and its environment

None of these uses the editor, so each is tested with no engine.
`python -m rig.tools.acpcheck NAME` runs them against an installed agent.
"""
