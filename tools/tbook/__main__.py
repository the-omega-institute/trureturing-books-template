import os
import sys

from . import require_python

if __name__ == "__main__":
    require_python()
    if os.environ.get("TBOOK_NATIVE_BOOK_CHECK") == "1":
        print(f"tbook uses Python {sys.version.split()[0]} at {sys.executable}", file=sys.stderr)
    from .cli import main
    sys.exit(main())
