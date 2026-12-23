"""Code written against ``main`` keeps working: every public name it could import still exists.

``data/main_api.json`` lists, per module, the public names defined in the modules of ``main`` (the
last release users run). A rename or a move keeps the old name as an alias, so no name may
disappear from this list. Regenerate the file only when ``main`` itself changes, with
``tests/make_main_api.py``.
"""

import importlib
import json
from pathlib import Path

import pytest

API = json.loads((Path(__file__).parent / "data" / "main_api.json").read_text())


@pytest.mark.parametrize("module", sorted(API))
def test_every_public_name_of_main_still_exists(module):
    found = importlib.import_module(module)
    missing = [name for name in API[module] if not hasattr(found, name)]
    assert not missing, f"{module} lost {missing}: keep them as aliases"


def test_the_list_covers_the_package():
    assert len(API) >= 35 and sum(map(len, API.values())) >= 350
