"""``python -m medika.knowledge build [--dest DIR] [--source FILE]`` (same as ``medika knowledge build``)."""

from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("-h", "--help"):
        print("usage: python -m medika.knowledge build [--dest DIR] [--source FILE]")
        return 0 if args else 2
    if args[0] != "build":
        print(f"unknown command: {args[0]} (try: build)", file=sys.stderr)
        return 2
    from medika.knowledge.references import cli_build

    return cli_build(args[1:])


if __name__ == "__main__":
    sys.exit(main())
