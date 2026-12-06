"""`python -m bitcomposer.translate.rhythm`: the rhythm half of the vocabulary counted from the readings and reported
(arrangement.main), the command the module had before it was split into this package."""
import sys

from .arrangement import main

if __name__ == "__main__":
    sys.exit(main())
