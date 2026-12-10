import atexit
import os
import shutil
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

# A test that forgets tests.home.isolate_home still never writes to the real ~/.claude/makeitso.
import tempfile  # noqa: E402

os.environ["MAKEITSO_HOME"] = tempfile.mkdtemp(prefix="makeitso-home-")
atexit.register(shutil.rmtree, os.environ["MAKEITSO_HOME"], ignore_errors=True)
