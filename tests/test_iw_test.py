"""IW TEST datasets: curated IW datasets restricted to a list of GRD SAFEs."""

import json

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from soba_reference_repo.benchmark import create_target as create_target_dataset
from soba_reference_repo.benchmark import create_test as create_test_dataset
from soba_reference_repo.validation import benchmark as validator
from soba_reference_repo.benchmark.iw_test import output_columns, read_recipe, read_safe_list
from soba_reference_repo.benchmark.product_format import validate_product

SAFES = [
    f"S1A_IW_GRDH_1SDV_2025020{day}T071250_2025020{day}T071319_057728_071DD2_C5A{day}.SAFE"
    for day in range(1, 5)
]
CCI = "S1A_curated_IW_20250201_20250204_20261204_DV_CCI-SEA-STATE-ALTI-L2-V5_1.0.parquet"
CMEMS = "S1A_curated_IW_20250201_20250204_20261204_DV_CMEMS-WAV-L3-ALTI-TAC_1.0.parquet"
SWOT = ("S1A_curated_IW_20250201_20250204_20261204_DV_PODAAC-SWOT-KARIN-L2-WINDWAVE-D0"
        "_1.0.parquet")
ASCAT = "S1A_curated_IW_20250201_20250204_20261215_DV_KNMI-ASCAT-METOP-25KM_1.0.parquet"


def _curated(path, points, **parameters):
    """A small curated dataset; ``points``: (SAFE, ref_lon)."""
    rows = []
    for safe, lon in points:
        start = pd.Timestamp(safe[17:32])
        yearday = start.strftime("%Y/%j")
        rows.append({
            "primary_key": f"{safe}_{lon:.4f}_10.0000", "sar_time": start,
            "sar_incidence_angle": 35.0, "sar_elevation_angle": 30.0,
            "sar_ground_heading": 190.0, "ref_distance_to_coast": 50.0,
            "sar_path_ocn": None, "sar_path_slc": None, "sar_path_grd": None,
            "sar_safe_grd": safe,
            "sar_safe_slc": f"S1A_IW_SLC__1S/{yearday}/" + safe.replace("GRDH", "SLC_"),
            "sar_safe_ocn": safe.replace("GRDH_1", "OCN__2"), "ref_lon": lon, "ref_lat": 10.0,
            "ref_time": start, "ref_source": "sensor", "ref_id": "granule.nc", "ref_flag": None,
            "ref_time_delta_min": 0.0, "sar_orbit_direction": "descending", **parameters})
    frame = pd.DataFrame(rows)
    frame["ref_flag"] = frame["ref_flag"].astype("Int64")
    text = {name: pa.string() for name in ("sar_path_ocn", "sar_path_slc", "sar_path_grd")}
    table = pa.Table.from_pandas(frame, preserve_index=False)
    for name, kind in text.items():
        table = table.set_column(table.column_names.index(name), name, table[name].cast(kind))
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, path)


@pytest.fixture
def recipe(tmp_path):
    _curated(tmp_path / CCI, [(SAFES[0], 1.0), (SAFES[2], 1.0)], swh_alti=2.0)
    _curated(tmp_path / CMEMS, [(SAFES[0], 1.0), (SAFES[0], 2.0)], swh_alti=3.0)
    _curated(tmp_path / SWOT, [(SAFES[1], 1.0), (SAFES[3], 1.0)], swh_swot=4.0)
    _curated(tmp_path / ASCAT, [(SAFES[1], 1.0), (SAFES[2], 1.0)],
             windspeed_scat=8.0, winddirection_scat=90.0)
    (tmp_path / "safes.csv").write_text(
        "sar_safe_grd,tasks\n" + f'{SAFES[0]},wave\n{SAFES[1]},"wave,wind"\n{SAFES[2]},wind\n')
    grd = (tmp_path / "l1/sentinel-1a/L1/IW/S1A_IW_GRDH_1S/2025/033" / SAFES[1])
    grd.mkdir(parents=True)
    path = tmp_path / "recipe.toml"
    path.write_text(f'''kind = "iw-test"
production_date = "20261222"
version = "0.1"
output_dir = "run"
safe_list = "safes.csv"
[archives]
l1 = ["{tmp_path}/l1"]
[[datasets]]
variable = "swh"
inputs = ["{CCI}", "{CMEMS}", "{SWOT}"]
[[datasets]]
variable = "wind-speed"
inputs = ["{ASCAT}"]
[[datasets]]
variable = "wind-direction"
inputs = ["{ASCAT}"]
''')
    return path


def _output(recipe, variable):
    return recipe.parent / f"run/S1_reference_test_dataset_IW_20261222_{variable}_0.1.parquet"


def test_run_keeps_the_listed_safes_of_each_task(recipe):
    assert create_test_dataset.main(["--recipe", str(recipe)]) == 0
    swh = pq.read_table(_output(recipe, "swh")).to_pandas()
    assert list(swh.columns) == output_columns("swh")
    # SAFES[2] is listed for the wind only, SAFES[3] is not listed
    assert swh["sar_safe_grd"].tolist() == [SAFES[0], SAFES[0], SAFES[1]]
    # the point shared by CCI and CMEMS comes from the first input
    assert swh["alti_swh"].tolist()[:2] == [2.0, 3.0]
    assert swh["swot_swh"].tolist()[2] == 4.0
    # each row fills the columns of its own reference only
    for name in ("lon", "lat", "time", "source", "swh"):
        assert swh[f"alti_{name}"].notna().tolist() == [True, True, False]
        assert swh[f"swot_{name}"].notna().tolist() == [False, False, True]
    assert not [name for name in swh.columns if name.startswith("ref_")
                and name != "ref_product"]
    assert swh["ref_product"].str.split("-").str[0].tolist() == ["CCI", "CMEMS", "PODAAC"]
    for variable, column, value in (("wind-speed", "scat_windspeed", 8.0),
                                    ("wind-direction", "scat_winddirection", 90.0)):
        wind = pq.read_table(_output(recipe, variable)).to_pandas()
        assert wind["sar_safe_grd"].tolist() == [SAFES[1], SAFES[2]]
        assert wind[column].tolist() == [value, value]
    manifest = json.loads((recipe.parent / "run/manifest.json").read_text())
    assert manifest["status"] == "complete"
    assert manifest["datasets"][0]["rows_dropped_same_primary_key"] == 1
    assert manifest["datasets"][0]["safes_without_row"] == []
    for item in manifest["datasets"]:
        assert (recipe.parent / "run" / item["report"]).is_file()


def test_paths_are_looked_up_again_and_attributes_written(recipe):
    create_test_dataset.main(["--recipe", str(recipe)])
    table = pq.read_table(_output(recipe, "swh"))
    paths = table["sar_path_grd"].to_pylist()
    assert paths[:2] == [None, None] and paths[2].endswith(SAFES[1])
    attributes = {k.decode(): v.decode() for k, v in table.schema.metadata.items()}
    assert json.loads(attributes["source alti"]) == [CCI, CMEMS]
    assert json.loads(attributes["source swot"]) == [SWOT]
    assert "source scat" not in attributes
    assert attributes["soba_split"] == "test"


def test_a_run_is_never_overwritten(recipe):
    create_test_dataset.main(["--recipe", str(recipe)])
    with pytest.raises(FileExistsError):
        create_test_dataset.main(["--recipe", str(recipe)])


def test_recipe_and_list_errors(recipe, tmp_path):
    text = recipe.read_text()
    recipe.write_text(text.replace('safe_list = "safes.csv"',
                                   'safe_list = "safes.csv"\nsafe_list_sha256 = "0"'))
    with pytest.raises(ValueError, match="sha256"):
        read_recipe(recipe)
    recipe.write_text(text.replace('"wind-speed"', '"rain"'))
    with pytest.raises(ValueError, match="variable"):
        read_recipe(recipe)
    recipe.write_text(text.replace(f'["{ASCAT}"]', '["other.parquet"]'))
    with pytest.raises(ValueError, match="not a curated IW dataset"):
        read_recipe(recipe)
    bad = tmp_path / "bad.csv"
    bad.write_text(f"sar_safe_grd,tasks\n{SAFES[0]},rain\n")
    with pytest.raises(ValueError, match="unknown tasks"):
        read_safe_list(bad)
    bad.write_text(f"sar_safe_grd,tasks\n{SAFES[0]},wave\n{SAFES[0]},wind\n")
    with pytest.raises(ValueError, match="repeated SAFE"):
        read_safe_list(bad)


def test_validation_rejects_a_missing_reference_value(recipe):
    create_test_dataset.main(["--recipe", str(recipe)])
    path = _output(recipe, "swh")
    table = pq.read_table(path)
    index = table.column_names.index("alti_swh")
    broken = table.set_column(index, table.schema.field("alti_swh"),
                              pa.array([None, 1.0, None], pa.float64()))
    pq.write_table(broken, path)
    with pytest.raises(ValueError, match="1 missing values in alti_swh"):
        validate_product(path)
    broken = table.set_column(index, table.schema.field("alti_swh"),
                              pa.array([1.0, 1.0, 1.0], pa.float64()))
    pq.write_table(broken, path)
    with pytest.raises(ValueError, match="another reference"):
        validate_product(path)


def test_target_of_a_mixed_test(recipe, capsys):
    create_test_dataset.main(["--recipe", str(recipe)])
    run, out = recipe.parent / "run", recipe.parent / "target"
    assert create_target_dataset.main(
        ["--test-dir", str(run), "--out-dir", str(out), "--html"]) == 0
    swh = pq.read_table(out / "S1_target_dataset_IW_20261222_swh_0.1.parquet")
    assert swh.column_names == [
        "primary_key", "sar_safe_grd", "sar_safe_slc", "sar_safe_ocn",
        "alti_lon", "alti_lat", "alti_time", "swot_lon", "swot_lat", "swot_time"]
    assert swh["alti_lon"].to_pylist() == [1.0, 2.0, None]
    assert swh["swot_lon"].to_pylist() == [None, None, 1.0]
    wind = pq.read_table(out / "S1_target_dataset_IW_20261222_wind-speed_0.1.parquet")
    assert not [name for name in wind.column_names if "wind" in name]
    assert (out / "report/S1_target_dataset_IW_20261222_swh_0.1.html").is_file()
    # the validator picks the contract of the IW files by itself, several at a time
    capsys.readouterr()
    assert validator.main(["--type", "target", "--file", *map(str, out.glob("*.parquet"))]) == 0
    assert "3/3 TARGET file(s) passed" in capsys.readouterr().out
    assert validator.main(["--type", "test", "--file", *map(str, run.glob("*.parquet"))]) == 0
    with pytest.raises(SystemExit) as error:
        validator.main(["--type", "target", "--file", str(_output(recipe, "swh"))])
    assert error.value.code == 1


def test_a_target_never_holds_the_reference_value(recipe):
    create_test_dataset.main(["--recipe", str(recipe)])
    table = pq.read_table(_output(recipe, "wind-speed"))
    path = recipe.parent / "S1_target_dataset_IW_20261222_wind-speed_0.1.parquet"
    pq.write_table(table.select(["primary_key", "sar_safe_grd", "sar_safe_slc", "sar_safe_ocn",
                                 "scat_lon", "scat_lat", "scat_time", "scat_windspeed"]), path)
    with pytest.raises(ValueError, match="unexpected columns"):
        validate_product(path)


@pytest.mark.parametrize("change, message", [
    (lambda t: t.drop_columns(["ref_product"]), "missing columns"),
    (lambda t: pa.concat_tables([t, t]), "repeated primary_key"),
    (lambda t: t.replace_schema_metadata({}), "global attributes"),
    (lambda t: t.set_column(t.column_names.index("ref_product"), "ref_product",
                            pa.array(["PODAAC-SWOT-KARIN-L2-WINDWAVE-D0"] * 3)), "disagree"),
    (lambda t: t.set_column(t.column_names.index("sar_time"), "sar_time",
                            pa.array(["x"] * 3)), "timestamp"),
])
def test_validation_errors(recipe, change, message):
    create_test_dataset.main(["--recipe", str(recipe)])
    path = _output(recipe, "swh")
    pq.write_table(change(pq.read_table(path)), path)
    with pytest.raises(ValueError, match=message):
        validate_product(path)


def test_a_file_name_outside_the_spec_is_named_in_the_error(tmp_path):
    from soba_reference_repo.benchmark import iw_test, product_format

    with pytest.raises(ValueError, match="not a curated IW dataset: notes.parquet"):
        iw_test._curated_product("notes.parquet")
    with pytest.raises(ValueError, match="file name of the spec: notes.parquet"):
        product_format.write_report(tmp_path / "notes.parquet", tmp_path / "notes.html")
