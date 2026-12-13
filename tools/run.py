"""Small repository command bus for local development capabilities."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from worktree_environment import (
    WorktreeEnvironmentError,
    install_dependencies,
    remove_worktree_resources,
    setup_worktree,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tools/run.py")
    commands = parser.add_subparsers(dest="command", required=True)

    install = commands.add_parser(
        "install-deps", help="install dependencies into this worktree"
    )
    install.add_argument("--apply", action="store_true", required=True)

    setup = commands.add_parser(
        "worktree-setup", help="create this worktree's local environment and database"
    )
    setup.add_argument("--apply", action="store_true", required=True)

    remove = commands.add_parser(
        "worktree-remove", help="inspect or remove this worktree's isolated database"
    )
    mode = remove.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--apply", action="store_true")
    remove.add_argument("--worktree-root", type=Path, required=True)

    args = parser.parse_args(argv)
    root = Path(__file__).resolve().parents[1]
    try:
        if args.command == "install-deps":
            install_dependencies(root)
        elif args.command == "worktree-setup":
            setup_worktree(root)
        else:
            remove_worktree_resources(root, args.worktree_root, args.apply)
    except WorktreeEnvironmentError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
