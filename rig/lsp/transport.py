"""The old name of `rig.transport`, which is no longer only for language
servers (doc/ACP.md 17)."""

from __future__ import annotations

from rig.transport import CHUNK, MAX_UNWRITTEN, Transport

__all__ = ["CHUNK", "MAX_UNWRITTEN", "Transport"]
