"""The build writes down the commit it is made from (ALG-22).

A wheel or a source archive made from a checkout holds `rig/_commit.txt`,
the short hash of the commit that was checked out.  `rig.about` reads it,
so that an installed Rig can say what it was built from.  Nothing is
written into the checkout: a checkout answers for itself, from git.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from hatchling.builders.hooks.plugin.interface import BuildHookInterface

STAMP = "rig/_commit.txt"


class CommitStamp(BuildHookInterface[Any]):
    _made: str | None = None

    def initialize(self, version: str, build_data: dict[str, Any]) -> None:
        root = Path(self.root)
        # An editable install is the checkout.  A source archive has no
        # repository, and the stamp of the build that made it is in its tree.
        if version == "editable" or not (root / ".git").exists():
            return
        try:
            done = subprocess.run(
                ["git", "-C", str(root), "rev-parse", "--short", "HEAD"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        except OSError, subprocess.SubprocessError:
            return
        commit = done.stdout.strip()
        if done.returncode != 0 or not commit:
            return
        self._made = tempfile.mkdtemp(prefix="rig-commit-")
        stamp = Path(self._made) / "_commit.txt"
        stamp.write_text(commit + "\n", encoding="utf-8")
        build_data["force_include"][str(stamp)] = STAMP

    def finalize(self, version: str, build_data: dict[str, Any], artifact_path: str) -> None:
        if self._made is not None:
            shutil.rmtree(self._made, ignore_errors=True)
            self._made = None
