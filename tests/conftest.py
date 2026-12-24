"""The tests never touch a real database: each run gets its own empty folder."""
import os
import tempfile

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="pretradar-tests-")
