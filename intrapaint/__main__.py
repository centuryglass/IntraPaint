"""Runs IntraPaint with `python -m intrapaint`. Unlike `IntraPaint.py`, it does not build a missing `image_fill`."""
import sys

from intrapaint.startup import main

if __name__ == '__main__':
    sys.exit(main())
