"""Command line entry point: ``python -m elevsim.run SCENARIO module:Class [...] --out runs/``.

In Python code use ``from elevsim import run`` instead of importing this module.
"""

import sys

from elevsim.runner import main

if __name__ == "__main__":
    sys.exit(main())
