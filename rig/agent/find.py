"""Where a program is, and the environment that an agent is given
(doc/ACP.md 7.2).

An application that is started from the Dock does not have the `PATH` of the
user's shell, and the adapters are scripts that need `node` on the `PATH`.
So the `PATH` of the user's login shell is asked for, once.

`npm install -g` puts the adapters in a directory that is often not on any
`PATH`, so a program that is not on the `PATH` is also looked for there.
Last, it is looked for among the programs that Rig.app brings with it, the
adapters and the vendors' programs of Claude and Codex (doc/DISTRIBUTION.md
3.3), so that the user need not install them.

`environment`, `program`, `version` and `launch` may run a program and wait
for it, for as long as `LIMIT` seconds.  The engine calls them from a worker
thread.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import signal
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass

from rig.agent.profiles import NEEDS, Profile

LIMIT = 5.0  # seconds that a shell or a `--version` is given

_MARK = "__RIG_PATH__"
_VERSION = re.compile(r"\d+\.\d+\.\d+")


def _output(
    argv: list[str],
    *,
    environment: Mapping[str, str] | None = None,
    limit: float = LIMIT,
    errors: bool = True,
) -> str | None:
    """What ARGV writes to its two outputs, or None if it cannot be run or
    does not finish in LIMIT seconds.  Without ERRORS, what it writes to its
    error output is dropped."""
    group = sys.platform != "win32"
    try:
        process = subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT if errors else subprocess.DEVNULL,
            env=None if environment is None else dict(environment),
            start_new_session=group,
        )
    except OSError, ValueError:
        return None
    try:
        out, _ = process.communicate(timeout=limit)
    except subprocess.TimeoutExpired:
        # What it started is stopped too.  The pipe is not read again: a
        # program that it left behind could hold the pipe open for ever.
        with contextlib.suppress(OSError):
            if group:
                os.killpg(process.pid, signal.SIGKILL)
            else:
                process.kill()
        process.wait()
        if process.stdout is not None:
            process.stdout.close()
        return None
    return out.decode("utf-8", errors="replace")


def login_path(shell: str | None = None) -> tuple[str | None, str]:
    """The `PATH` of the user's login shell.  If it cannot be read, the first
    value is None and the second is a sentence that says why."""
    if sys.platform == "win32":
        return None, ""  # the environment is the same however a program is started
    shell = shell or os.environ.get("SHELL")
    if not shell:
        return None, "SHELL is not set, so the PATH of the engine is used"
    # A login shell may print other things, such as a greeting, so the value
    # is put between two marks.
    out = _output([shell, "-lc", f'printf "{_MARK}%s{_MARK}" "$PATH"'])
    parts = out.split(_MARK) if out is not None else []
    if len(parts) < 3 or not parts[-2]:
        return None, f"{shell} did not give its PATH, so the PATH of the engine is used"
    return parts[-2], ""


# The answer of `login_path`, which is asked for once.
_login: tuple[str | None, str] | None = None


# The directory of npm's global programs, by the `npm` that was asked and the
# environment that it was asked in.  The whole environment is part of the
# key, because npm's settings file may name any variable (`prefix=${VAR}/npm`),
# and two profiles may have different environments.  Each is asked once.
_npm: dict[tuple[str, frozenset[tuple[str, str]]], str | None] = {}


def refresh() -> None:
    """Forget the `PATH` of the login shell and the directory of npm's
    programs, so that they are read again."""
    global _login
    _login = None
    _npm.clear()


def problem() -> str:
    """Why `environment` has the engine's `PATH`, or the empty string if it
    has the login shell's."""
    return _login[1] if _login is not None else ""


def environment(base: Mapping[str, str] | None = None) -> dict[str, str]:
    """The environment for agents: BASE, which is the engine's own unless it
    is given, with `PATH` replaced by that of the user's login shell."""
    global _login
    if _login is None:
        _login = login_path()
    found = dict(os.environ if base is None else base)
    if _login[0] is not None:
        found["PATH"] = _login[0]
    return found


def npm_bin(environment: Mapping[str, str]) -> str | None:
    """The directory in which `npm install -g` puts programs, which
    `npm prefix -g` gives, or None if there is no `npm` on the `PATH` of
    ENVIRONMENT or it does not say."""
    npm = shutil.which("npm", path=environment.get("PATH", os.defpath))
    if npm is None:
        return None
    key = (npm, frozenset(environment.items()))
    if key not in _npm:
        # A warning of npm's goes to its error output, and is not the answer.
        out = _output([npm, "prefix", "-g"], environment=environment, errors=False)
        rows = [row.strip() for row in (out or "").splitlines() if row.strip()]
        prefix = rows[-1] if rows else ""
        # On Windows the programs are in the prefix itself.
        directory = prefix if sys.platform == "win32" else os.path.join(prefix, "bin")
        _npm[key] = directory if os.path.isabs(prefix) else None
    return _npm[key]


def bundled_bin() -> str:
    """The directory of the programs that Rig.app brings with it, in the
    engine's own environment (doc/DISTRIBUTION.md 3.3).  It is there only
    in the app: the build puts it there."""
    return os.path.join(sys.prefix, "share", "rig", "agents", "bin")


def program(name: str, environment: Mapping[str, str]) -> str | None:
    """The path of the program NAME, or None.  It is looked for on the
    `PATH` of ENVIRONMENT, then among npm's global programs, because the
    directory of those is often on no `PATH`, and last among the programs
    that the app brings, so that a copy that the user installed is the one
    that runs (decisions A7 and R1)."""
    found = shutil.which(name, path=environment.get("PATH", os.defpath))
    if found is None and not os.path.dirname(name):
        directory = npm_bin(environment)
        if directory is not None:
            found = shutil.which(name, path=directory)
        if found is None:
            found = shutil.which(name, path=bundled_bin())
    return found


def version(program: str, environment: Mapping[str, str] | None = None) -> str | None:
    """The version that `PROGRAM --version` prints: the first number of the
    form `1.2.3` in its output, or None."""
    out = _output([program, "--version"], environment=environment)
    found = _VERSION.search(out) if out is not None else None
    return found.group(0) if found is not None else None


def at_least(found: str, wanted: str) -> bool:
    """Whether the version FOUND is WANTED or newer."""

    def numbers(text: str) -> tuple[int, ...]:
        return tuple(int(part) for part in re.findall(r"\d+", text))

    return numbers(found) >= numbers(wanted)


def cleaned(environment: Mapping[str, str], profile: Profile) -> tuple[dict[str, str], list[str]]:
    """ENVIRONMENT without the variables of PROFILE that hold an API key,
    and the names of those that were removed.  A variable that the profile's
    `keep` names stays (decision A8)."""
    removed = [name for name in profile.remove if name in environment and name not in profile.keep]
    return {name: value for name, value in environment.items() if name not in removed}, removed


_OFF = ("", "0", "false", "no", "off")


def provider(environment: Mapping[str, str], profile: Profile) -> str:
    """The name of the cloud provider that a variable of ENVIRONMENT
    selects for PROFILE's agent, or the empty string.  A variable that is
    set to nothing, or to a word for no, selects none."""
    for name, title in profile.providers.items():
        if environment.get(name, "").strip().lower() not in _OFF:
            return title
    return ""


@dataclass(frozen=True)
class Launch:
    """How a profile's agent is started on this machine, or why it cannot be."""

    argv: tuple[str, ...]
    # The whole environment of the program: nothing is added to it.
    environment: Mapping[str, str]
    removed: tuple[str, ...]  # the variables that were not passed on
    needs: str | None = None  # the path of the vendor's own program
    version: str | None = None  # of `needs`, if it was read
    # A sentence that says what is missing, or the empty string.
    missing: str = ""
    # How what is missing is installed, as text to show, if the profile says.
    install: str = ""
    # The cloud provider that a variable of the environment selects, or the
    # empty string: the session is then billed through it.
    provider: str = ""
    # The variables that hold an API key and were passed on, because the
    # profile's `keep` names them: the session may be billed per token.
    kept: tuple[str, ...] = ()


def own(profile: Profile, base: Mapping[str, str] | None = None) -> Launch:
    """How the vendor's own program of PROFILE, which is its `needs`, is
    started in a terminal (doc/ACP.md 15), with the environment that its
    agent is given.  The adapter is not looked for: this way to run an
    agent does not use it."""
    cleared, removed = cleaned(environment() if base is None else base, profile)
    for name, value in profile.env.items():
        if NEEDS not in value:
            cleared[name] = value
    found = program(profile.needs, cleared) if profile.needs else None
    missing = install = ""
    if not profile.needs:
        missing = f"{profile.title} has no program of its own to run in a terminal"
    elif found is None:
        missing = f"{profile.needs} is not installed, or is not on the PATH"
        install = profile.needs_install or (
            profile.install if profile.needs == profile.command[0] else ""
        )
    return Launch(
        argv=(found or profile.needs,),
        environment=cleared,
        removed=tuple(removed),
        needs=found,
        missing=missing,
        install=install,
        provider=provider(cleared, profile),
        kept=tuple(name for name in profile.remove if name in cleared),
    )


def launch(profile: Profile, base: Mapping[str, str] | None = None) -> Launch:
    """Look for the programs of PROFILE and make its environment.  BASE is
    the environment to start from, which is `environment()` unless it is
    given."""
    cleared, removed = cleaned(environment() if base is None else base, profile)
    # The profile's own variables are set before anything is looked for, so
    # that a `PATH` among them is the one that is searched.
    for name, value in profile.env.items():
        if NEEDS not in value:
            cleared[name] = value
    adapter = program(profile.command[0], cleared)
    needs = program(profile.needs, cleared) if profile.needs else None
    found: str | None = None
    missing = install = ""
    # The program of `needs` may be the program of `command`, as `agy` is.
    needs_install = profile.needs_install or (
        profile.install if profile.needs == profile.command[0] else ""
    )
    if adapter is None:
        missing = f"{profile.command[0]} is not installed, or is not on the PATH"
        install = profile.install
    elif profile.needs and needs is None:
        missing = f"{profile.needs} is not installed, or is not on the PATH"
        install = needs_install
    elif needs is not None and profile.needs_version:
        found = version(needs, cleared)
        # A version that cannot be read stops nothing: the agent says what
        # is wrong itself, if anything is.
        if found is not None and not at_least(found, profile.needs_version):
            missing = (
                f"{profile.needs} {found} is too old: "
                f"{profile.title} needs {profile.needs_version} or newer"
            )
            install = needs_install
    for name, value in profile.env.items():
        if NEEDS in value and needs is not None:
            cleared[name] = value.replace(NEEDS, needs)
    return Launch(
        argv=(adapter or profile.command[0], *profile.command[1:]),
        environment=cleared,
        removed=tuple(removed),
        needs=needs,
        version=found,
        missing=missing,
        install=install,
        provider=provider(cleared, profile),
        kept=tuple(name for name in profile.remove if name in cleared),
    )
