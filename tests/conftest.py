"""The tests never touch a real database: each run gets its own empty folder."""
import os
import tempfile

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="pretradar-tests-")

import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))  # each file can also be run alone
