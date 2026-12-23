"""The console commands: every command of ``main`` is kept, and each one points to its code.

A new name is only added beside an old one (``soba_wv_catalogue_report`` beside
``soba_catalogue_report``), so the scripts and jobs written for ``main`` keep working.
"""

import importlib
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["scripts"]
# The commands of main (pyproject.toml [project.scripts]).
MAIN = ("soba_create_test_dataset", "soba_reference_repo", "soba_curate_dataset",
        "soba_catalogue_report", "soba_iw_catalogue_report", "soba_html_report",
        "soba_validate_parquets", "soba_build_coalign", "soba_produce_challenger",
        "soba_create_target_dataset", "soba_rename_test_references")


def test_every_command_of_main_is_kept():
    assert not [name for name in MAIN if name not in SCRIPTS]


@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_each_command_points_to_a_function(name):
    module, _, attribute = SCRIPTS[name].partition(":")
    assert callable(getattr(importlib.import_module(module), attribute))


def test_the_new_names_run_the_former_commands():
    assert SCRIPTS["soba_wv_catalogue_report"] == SCRIPTS["soba_catalogue_report"]
    assert SCRIPTS["soba_reference_repo"] == SCRIPTS["soba_create_test_dataset"]


def test_the_readme_names_every_command():
    readme = (ROOT / "README.md").read_text()
    assert not [name for name in SCRIPTS if f"`{name}" not in readme]
