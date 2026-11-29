"""List and check the themes (doc/THEMES.md 10.1).

python -m rig.tools.themes list              every theme: name, family, dark or light, whose
python -m rig.tools.themes check [NAME...]   what each leaves unset, and what is hard to read
python -m rig.tools.themes check -v NAME     with every face it does not set itself

`check` fails if a theme has an error.
"""

from __future__ import annotations

import argparse
import sys

from rig.display import themes


def _list() -> int:
    for item in themes.listed():
        where = item.origin if item.path is None else f"{item.origin}  {item.path}"
        wrong = f"  ERROR {item.error}" if item.error else ""
        print(f"{item.name:36} {item.family:24} {item.appearance:6} {where}{wrong}")
    return 0


def _check(names: list[str], verbose: bool) -> int:
    failed = 0
    for name in names or themes.names():
        try:
            report = themes.check(name)
        except themes.NoTheme as exc:
            print(f"{name}: {exc}")
            failed += 1
            continue
        failed += bool(report.errors)
        lines = themes.describe(report, verbose=verbose)
        print(f"{name}: {'nothing to report' if not lines else ''}")
        for line in lines:
            print(f"  {line}")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m rig.tools.themes", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list")
    check = commands.add_parser("check")
    check.add_argument("names", nargs="*")
    check.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "list":
        return _list()
    return _check(args.names, args.verbose)


if __name__ == "__main__":
    sys.exit(main())
