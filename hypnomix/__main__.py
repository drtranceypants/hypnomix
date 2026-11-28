"""python -m hypnomix: the same entry point as the hypnomix command (and python -m hypnomix.cli)."""
import sys

from hypnomix.cli import main

if __name__ == "__main__":
    sys.exit(main())
