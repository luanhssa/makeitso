"""Keep the user's makeitso folder of each test in a temporary folder, never the real home."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock


def isolate_home(case: unittest.TestCase) -> Path:
    tmp = tempfile.TemporaryDirectory()
    case.addCleanup(tmp.cleanup)
    patcher = mock.patch.dict(os.environ, {"MAKEITSO_HOME": tmp.name})
    patcher.start()
    case.addCleanup(patcher.stop)
    return Path(tmp.name)
