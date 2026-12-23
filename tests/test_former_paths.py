"""Code written for the flat layout of ``main`` keeps working after the move into packages.

Each former module path is the new module itself (``soba_reference_repo.swot_test is
soba_reference_repo.benchmark.swot``), so imports, patches and ``python -m`` through it behave
as before. ``test_main_api.py`` checks the names of ``main``; this file checks the paths.
"""

import importlib
import subprocess
import sys

import pytest

# Former path -> module (under soba_reference_repo).
FORMER = {
    "alti_report": "reports.alti",
    "buoy_report": "reports.buoy",
    "catalogue_report": "reports.wv_catalogue",
    "curated_report": "reports.curated",
    "hscat_coverage": "reports.hscat_coverage",
    "hscat_report": "reports.hscat",
    "html_report": "reports.html",
    "iw_catalogue_report": "reports.grd_catalogue",
    "pdf_support": "reports.latex",
    "plotting": "reports.plotting",
    "swot_test": "benchmark.swot",
    "hscat_test": "benchmark.hscat",
    "create_test_dataset": "benchmark.create_test",
    "create_target_dataset": "benchmark.create_target",
    "challenger": "benchmark.challenger",
    "iw_test": "benchmark.iw_test",
    "product_format": "benchmark.product_format",
    "rename_test_references": "benchmark.rename_test_references",
    "validator": "validation.benchmark",
    "dataset_validator": "validation.catalogue",
    "curate_dataset": "curation.run",
    "quality_disclaimers": "curation.quality_disclaimers",
}
# The former modules that ran as ``python -m soba_reference_repo.<name>``.
COMMANDS = ("alti_report", "catalogue_report", "challenger", "create_target_dataset",
            "create_test_dataset", "curate_dataset", "html_report", "iw_catalogue_report",
            "rename_test_references", "validator")
# Every name the former curation.py defined or imported (it is now the curation package).
CURATION = (
    "ANCILLARY_COLUMNS", "BATCH_ROWS", "DEFAULT_SWOT_RULES", "LIBRARY", "MODES", "POINT_NAME_RE",
    "REFERENCE_KIND", "S1_IW_NAME_RE", "S1_WV_ALTI_NAME_RE", "S1_WV_BUOY_NAME_RE",
    "_CATALOGUE_PRODUCT", "_CATALOGUE_ROW_ATTRIBUTES", "_DATE", "_DATE_FORMATS", "_DEFAULT_SPEC",
    "_curated_filename_parts", "_imagette_circstd_mask", "_is_valid_yyyymmdd", "_keys",
    "_parse_catalogue_date", "_point_match", "_validate_clause", "_validate_curated_run",
    "clause_mask", "curate_frame", "curated_filename", "curated_global_attributes",
    "curated_sar_bounds", "is_rcm", "is_safe_level", "merge_curated", "read_recipe",
    "resolve_rules", "validate_filter_columns", "validate_rule_order", "write_curated",
    "write_curated_batched",
    "Path", "datetime", "deepcopy", "flagged_safe_mask", "json", "math", "missions", "np", "pa",
    "pd", "pq", "re", "references", "tomllib",
)


@pytest.mark.parametrize("old,new", sorted(FORMER.items()))
def test_a_former_path_is_the_new_module(old, new):
    module = importlib.import_module(f"soba_reference_repo.{new}")
    assert importlib.import_module(f"soba_reference_repo.{old}") is module
    assert getattr(importlib.import_module("soba_reference_repo"), old) is module


def test_every_import_form_gives_the_new_module():
    import soba_reference_repo.swot_test
    import soba_reference_repo.swot_test as aliased
    from soba_reference_repo import swot_test
    from soba_reference_repo.benchmark import swot
    from soba_reference_repo.swot_test import run_recipe

    assert soba_reference_repo.swot_test is aliased is swot_test is swot
    assert run_recipe is swot.run_recipe


def test_a_patch_through_a_former_path_reaches_the_new_module(monkeypatch):
    from soba_reference_repo.benchmark import swot

    def compile_pdf(*args, **kwargs):
        return None

    monkeypatch.setattr("soba_reference_repo.swot_test.compile_pdf", compile_pdf)
    assert swot.compile_pdf is compile_pdf


def test_the_curation_package_has_every_name_of_the_former_module():
    from soba_reference_repo import curation
    from soba_reference_repo.curation import naming, recipe, rules, writing

    assert not [name for name in CURATION if not hasattr(curation, name)]
    assert curation.read_recipe is recipe.read_recipe and curation.clause_mask is rules.clause_mask
    assert curation.curated_filename is naming.curated_filename
    assert curation.write_curated is writing.write_curated


def test_python_m_on_a_former_path_runs_the_command():
    # Started together: each one imports the package and its plotting libraries.
    runs = {name: subprocess.Popen([sys.executable, "-m", f"soba_reference_repo.{name}", "--help"],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            for name in COMMANDS}
    for name, run in runs.items():
        out, err = run.communicate(timeout=300)
        assert run.returncode == 0, (name, err)
        assert out.startswith("usage:"), (name, out[:200])
