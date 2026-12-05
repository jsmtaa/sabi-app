"""Entry point: ``python -m sabi`` (owned by Lead).

Setup (from the repo root):
    pip install -e .        # once; installs dependencies and makes `sabi` importable
    python -m sabi          # add --debug for timing logs

Without installing: ``set PYTHONPATH=src`` (cmd) or ``$env:PYTHONPATH="src"``
(PowerShell), then ``python -m sabi``.
"""

from __future__ import annotations

import argparse
import logging

from sabi.app import App
from sabi.config import load_settings


def main() -> None:
    parser = argparse.ArgumentParser(prog="sabi", description="SABI dictation")
    parser.add_argument("--debug", action="store_true", help="verbose logging")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    App(load_settings()).run()


if __name__ == "__main__":
    main()
