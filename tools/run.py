"""Small repository command bus for local development capabilities."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from worktree_environment import (
    WorktreeEnvironmentError,
    bootstrap_worktree,
    install_dependencies,
    remove_worktree_resources,
    run_worktree_python,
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

    bootstrap = commands.add_parser(
        "worktree-bootstrap", help="install dependencies and prepare this worktree"
    )
    bootstrap.add_argument("--apply", action="store_true", required=True)

    python = commands.add_parser(
        "worktree-python", help="run Python commands with this worktree's environment"
    )
    python.add_argument("arguments", nargs=argparse.REMAINDER)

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
        elif args.command == "worktree-bootstrap":
            bootstrap_worktree(root)
        elif args.command == "worktree-python":
            arguments = args.arguments
            if arguments and arguments[0] == "--":
                arguments = arguments[1:]
            return run_worktree_python(root, arguments)
        else:
            remove_worktree_resources(root, args.worktree_root, args.apply)
    except WorktreeEnvironmentError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
