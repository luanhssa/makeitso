"""Entry point used by bin/makeitso and bin/makeitso.cmd.

Python runs with -I, so the script folder is not on sys.path: add it here.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from makeitso.cli import main  # noqa: E402

sys.exit(main())
