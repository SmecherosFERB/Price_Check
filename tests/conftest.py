"""The tests never touch a real database: each run gets its own empty folder."""
import os
import tempfile

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="pretradar-tests-")

import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))  # each file can also be run alone

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def no_words_looked_up_online(request, monkeypatch):
    """Typo fixing asks ShopMania about unknown words; the tests never go out on the internet."""
    import app as appmod

    async def nothing(_w, _settings):
        return None
    if "real_word" not in request.node.name:
        monkeypatch.setattr(appmod, "is_real_word", nothing)
