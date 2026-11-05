"""The entry point of the packaged app (a script outside the package, so the package's relative imports work)."""

import sys

from cceditz.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
