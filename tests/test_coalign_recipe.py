"""Coalign recipe: one TOML file holds the run settings and every ancillary data path."""

import pytest
from coalign_fixtures import make_archive, make_item, point, write_day
from test_coalign_ancillary_tengeop import write_summary

from soba_reference_repo.coalign.recipe import ANCILLARY, read_recipe, run_recipe

BASE = """
stac_root = "stac"
output_dir = "out"
production_date = "20261126"
version = "0.1"
start = "2026-11-19"
end = "2026-11-19"
products = ["scat/hscat_hy-2b_25km"]
"""


def write(tmp_path, text):
    path = tmp_path / "coalign.toml"
    path.write_text(text)
    return path


def test_paths_are_resolved_relative_to_the_recipe(tmp_path):
    recipe = read_recipe(write(tmp_path, BASE + '[ancillary]\ntengeop = "dl"\n'))
    assert recipe["stac_root"] == (tmp_path / "stac").resolve()
    assert recipe["output_dir"] == (tmp_path / "out").resolve()
    assert recipe["ancillary"] == {"tengeop": (tmp_path / "dl").resolve()}
    assert recipe["sar_missions"] is None
    assert recipe["satellites"] is None              # the former name, still in the recipe


def test_ancillary_table_is_optional(tmp_path):
    assert read_recipe(write(tmp_path, BASE))["ancillary"] == {}


@pytest.mark.parametrize("text,message", [
    (BASE + 'extra = 1\n', "unknown keys"),
    (BASE.replace('version = "0.1"', ""), "missing keys"),
    (BASE.replace('"0.1"', '"1"'), "version"),
    (BASE.replace('"20261126"', '"2026-11-26"'), "production_date"),
    (BASE.replace('"2026-11-19"\nend', '"19/11/2026"\nend'), "start"),
    (BASE.replace('["scat/hscat_hy-2b_25km"]', "[]"), "products"),
    (BASE + '[ancillary]\nnonsense = "/x"\n', "unknown ancillary"),
    (BASE + '[ancillary]\ntengeop = 3\n', "path"),
    (BASE + 'satellites = ["S1X"]\n', "satellites"),            # as on main: old callers match it
    (BASE + 'sar_missions = ["S1X"]\n', "sar_missions .* must be a list of S1A..S1D"),
    (BASE + 'sar_missions = ["S1A"]\nsatellites = ["S1A"]\n', "same key"),
    (BASE + 'sar_missions = ["RCM1"]\n', "S1A..S1D"),
])
def test_invalid_recipes_are_rejected(tmp_path, text, message):
    with pytest.raises(ValueError, match=message):
        read_recipe(write(tmp_path, text))


def test_recipes_written_with_the_former_names_still_work(tmp_path):
    from soba_reference_repo import spec
    from soba_reference_repo.coalign.recipe import SATELLITE

    recipe = read_recipe(write(tmp_path, BASE + 'satellites = ["S1A", "S1C"]\n'))
    assert recipe["sar_missions"] == recipe["satellites"] == ["S1A", "S1C"]
    assert SATELLITE is spec.S1_MISSION_RE and SATELLITE.fullmatch("S1D")


def test_a_product_named_without_the_platform_folder_is_found_under_it(tmp_path):
    """soba_matchups moved its collections to s1/ (and rcm/): an older recipe still builds."""
    ocn_dir = make_archive(tmp_path / "arch")
    write_day(tmp_path / "stac" / "s1" / "scat" / "hscat_hy-2b_25km", "2026-11-19",
              [make_item(ocn_dir, 1, [point(-72.33, -66.2, wind_speed=11.0)])])
    with pytest.warns(UserWarning, match="s1/scat/hscat_hy-2b_25km"):
        paths, _ = run_recipe(write(tmp_path, BASE))
    assert len(paths) == 1


def test_product_dirs_prefers_the_folder_named_and_warns_when_none_exists(tmp_path):
    import warnings

    from soba_reference_repo.coalign.recipe import product_dirs

    (tmp_path / "s1" / "swot" / "d2").mkdir(parents=True)
    (tmp_path / "swot" / "d0").mkdir(parents=True)
    (tmp_path / "rcm" / "alti" / "cci").mkdir(parents=True)
    with warnings.catch_warnings():
        warnings.simplefilter("error")             # a folder found where named: no warning
        assert product_dirs({"stac_root": tmp_path, "sar_mode": "WV",
                             "products": ["swot/d0", "s1/swot/d2"]}) == [
            tmp_path / "swot" / "d0", tmp_path / "s1" / "swot" / "d2"]
    with pytest.warns(UserWarning, match="rcm/alti/cci"):
        assert product_dirs({"stac_root": tmp_path, "sar_mode": "SC50M",
                             "products": ["alti/cci"]}) == [tmp_path / "rcm" / "alti" / "cci"]
    with pytest.warns(UserWarning, match="gives no row"):
        assert product_dirs({"stac_root": tmp_path, "sar_mode": "IW",
                             "products": ["alti/cmems"]}) == [tmp_path / "alti" / "cmems"]


def test_a_source_without_a_reader_yet_is_refused(tmp_path, monkeypatch):
    from soba_reference_repo.coalign import recipe as recipe_module

    monkeypatch.setitem(recipe_module.ANCILLARY, "imerg", False)
    with pytest.raises(ValueError, match="not implemented"):
        read_recipe(write(tmp_path, BASE + '[ancillary]\nimerg = "/x"\n'))


def test_every_ancillary_source_of_the_project_is_named():
    """The recipe knows all agreed sources, and each one has a reader now."""
    assert set(ANCILLARY) == {"tengeop", "imerg", "ecmwf", "era5", "ww3", "gebco", "seaice"}
    assert [k for k, v in ANCILLARY.items() if v] == [
        "tengeop", "imerg", "ecmwf", "era5", "ww3", "gebco", "seaice"]


def test_a_missing_ancillary_folder_fails_instead_of_leaving_nulls(tmp_path):
    path = write(tmp_path, BASE + '[ancillary]\ntengeop = "does_not_exist"\n')
    with pytest.raises(FileNotFoundError, match="tengeop"):
        run_recipe(path)


def test_run_recipe_builds_files_with_classes_and_records_the_paths(tmp_path):
    import pyarrow.parquet as pq
    ocn_dir = make_archive(tmp_path / "arch")
    write_day(tmp_path / "stac" / "scat" / "hscat_hy-2b_25km", "2026-11-19",
              [make_item(ocn_dir, 1, [point(-72.33, -66.2, wind_speed=11.0)])])
    write_summary(tmp_path / "dl")
    path = write(tmp_path, BASE + '[ancillary]\ntengeop = "dl"\n')
    paths, counts = run_recipe(path)
    assert [p.parent for p in paths] == [(tmp_path / "out").resolve()]
    table = pq.read_table(paths[0])
    assert table.column("class_1").to_pylist() == ["POS"]
    meta = {k.decode(): v.decode() for k, v in table.schema.metadata.items()}
    assert meta["ancillary path tengeop"] == str((tmp_path / "dl").resolve())
    assert meta["recipe_path"] == str(path.resolve())
    assert counts["no_class"] == 0


def test_cli_runs_a_recipe_and_the_example_recipe_is_valid(tmp_path, capsys):
    from pathlib import Path

    from soba_reference_repo.coalign.recipe import main

    ocn_dir = make_archive(tmp_path / "arch")
    write_day(tmp_path / "stac" / "scat" / "hscat_hy-2b_25km", "2026-11-19",
              [make_item(ocn_dir, 1, [point(-72.33, -66.2, wind_speed=11.0)])])
    path = write(tmp_path, BASE)
    assert main(["--recipe", str(path)]) == 0
    assert "1 rows" in capsys.readouterr().out
    example = Path(__file__).parents[1] / "examples" / "coalign.toml"
    recipe = read_recipe(example)
    assert set(recipe["ancillary"]) == {
        "tengeop", "ecmwf", "era5", "ww3", "gebco", "seaice", "imerg"}
    assert len(recipe["products"]) == 4
