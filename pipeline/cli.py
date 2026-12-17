"""Command-line entry point for the TikTok clip pipeline."""

from __future__ import annotations

import logging
import sys

from .orchestrator import default_cli


def main() -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s"
    )
    return default_cli()


if __name__ == "__main__":
    sys.exit(main())
