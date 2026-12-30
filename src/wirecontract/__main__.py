"""Module entrypoint for `python -m wirecontract`."""

import sys

from wirecontract.cli import main

if __name__ == "__main__":
    sys.exit(main())
