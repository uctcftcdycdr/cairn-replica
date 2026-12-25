"""Command-line entry point."""

from __future__ import annotations

import argparse

from .core import Blackboard
from .server import serve


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Cairn Replica blackboard API")
    parser.add_argument("--db", default="./cairn.db", help="SQLite database path")
    parser.add_argument("--host", default="127.0.0.1", help="bind address")
    parser.add_argument("--port", default=8000, type=int, help="TCP port")
    args = parser.parse_args()
    board = Blackboard(args.db)
    try:
        serve(board, args.host, args.port)
    finally:
        board.close()


if __name__ == "__main__":
    main()
