"""python -m pumpfun_bot.screening → paper screening entrypoint."""

from __future__ import annotations

import sys

from pumpfun_bot.cli import build_parser, main


def _inject_paper_flag() -> None:
    if "--paper-screen" not in sys.argv:
        sys.argv.insert(1, "--paper-screen")


if __name__ == "__main__":
    _inject_paper_flag()
    # Ensure parser accepts the injected flag path through the shared CLI.
    build_parser()
    main()
