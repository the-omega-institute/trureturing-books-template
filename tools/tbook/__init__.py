"""tbook: build, verify and publish trureturing monographs.

Every theorem-like environment in a book must cite a Lean declaration that is
kernel-verified and frozen in trureturing (``Golden/Frozen/state``) at the commit
pinned in ``trureturing.lock.json``. This package checks that rule and renders the
books to HTML (mdBook), PDF (Typst) and EPUB (Apple Books).
"""

import sys

PY_MIN = (3, 11)


def require_python():
    if sys.version_info[:2] < PY_MIN:
        raise SystemExit(f"tbook requires Python {'.'.join(map(str, PY_MIN))} or newer. "
                         f"Selected {sys.executable} ({sys.version.split()[0]}).")


__version__ = "0.1.0"
