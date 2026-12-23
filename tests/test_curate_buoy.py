"""Curation of the wave buoy catalogues (reference INSITU_CMEMS_WAVE_CERSAT)."""

import datetime as dt
import json

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from coalign_fixtures import make_archive, make_item, point, write_day

from soba_reference_repo import curation
from soba_reference_repo.curation import run as curate_dataset
from soba_reference_repo.coalign.catalogue import build_catalogues
from soba_reference_repo.coalign.wv import slc_safe_dir
from soba_reference_repo.validation.catalogue import validate_dataset

PRODUCT = "INSITU_CMEMS_WAVE_CERSAT"
NAME = f"S1C_coaligned_catalogue_WV_20261119_20261119_20261126_SV_{PRODUCT}_0.1.parquet"


def buoy_point(lon, lat, **fields):
    base = {"platform_id": "41044", "swh": 2.5, "swh_rejection_flag": 0, "vhm0": 2.4,
            "vhm0_qc": 1, "position_qc": 1, "time_qc": 1, "sensor_level": 0, "data_mode": "nrt"}
    base.update(fields)
    return point(lon, lat, **base)


def build_buoy_catalogue(tmp_path):
    """A real buoy catalogue (three records of one imagette) made by the coalign builder."""
    ocn_dir = make_archive(tmp_path / "arch")
    product = tmp_path / "stac" / "buoy" / "wv_cmems-cersat"
    points = [buoy_point(-72.33, -66.2, platform_id=f"4104{i}") for i in range(3)]
    item = make_item(ocn_dir, 1, points, source="CMEMS in situ wave",
                     version="CERSAT/SIAM daily files, nrt")
    item["properties"]["sarmatchup:matchups"][0]["reference_file"] = "cmems_wave.parquet"
    write_day(product, "2026-11-19", [item], reference_product=PRODUCT, layout="ocn/wv")
    paths, _ = build_catalogues([product], "2026-11-19", "2026-11-19", tmp_path / "catalogues",
                                production="20261126", slc_lookup=slc_safe_dir)
    return paths[0]


def with_sar_times(path, times):
    """Rewrite a catalogue with other SAR times (same schema and metadata)."""
    table = pq.read_table(path)
    index = table.schema.get_field_index("sar_time")
    stamps = pa.array(times, type=table.schema.field("sar_time").type)
    pq.write_table(table.set_column(index, table.schema.field("sar_time"), stamps), path)
    return path


def recipe_text(entries, output_dir="run", extra="", rules=None):
    rules = rules or [("sar_start", "SAR acquisitions after 2026-11-19", "2026-11-19")]
    lines = ['reference = "buoy"', f'output_dir = "{output_dir}"',
             'production_date = "20261201"', 'version = "0.1"', extra, ""]
    for mission, path in entries:
        lines += ["[[catalogues]]", f'mission = "{mission}"', f'path = "{path}"']
        for rule_id, name, date in rules:
            lines += ["[[catalogues.rules]]", f'id = "{rule_id}"', f'name = "{name}"',
                      f'clauses = [["sar_time", "date_gt", "{date}"]]']
        lines.append("")
    return "\n".join(lines)


def write_recipe(tmp_path, entries, **kwargs):
    path = tmp_path / "recipe.toml"
    path.write_text(recipe_text(entries, **kwargs))
    return path


def test_a_buoy_recipe_is_read_and_the_catalogue_name_is_accepted(tmp_path):
    catalogue = build_buoy_catalogue(tmp_path)
    parsed = curation.read_recipe(write_recipe(tmp_path, [("S1C", catalogue)]))
    assert parsed["reference"] == "buoy"
    assert parsed["catalogues"][0]["path"].name == NAME


def test_one_mission_may_hold_the_vv_and_the_hh_catalogue(tmp_path):
    first = build_buoy_catalogue(tmp_path)
    second = tmp_path / NAME.replace("_SV_", "_SH_")
    second.write_bytes(first.read_bytes())
    parsed = curation.read_recipe(write_recipe(tmp_path, [("S1C", first), ("S1C", second)]))
    assert len(parsed["catalogues"]) == 2


def test_a_buoy_recipe_refuses_a_catalogue_of_another_reference(tmp_path):
    other = tmp_path / ("S1A_coaligned_catalogue_WV_20190116_20260629_20260908_"
                        "SV_KNMI-HSCAT-HY2-25km_0.2.parquet")
    other.touch()
    with pytest.raises(ValueError, match="mission/filename conflict"):
        curation.read_recipe(write_recipe(tmp_path, [("S1A", other)]))


def test_an_unknown_reference_error_lists_buoy(tmp_path):
    catalogue = build_buoy_catalogue(tmp_path)
    path = write_recipe(tmp_path, [("S1C", catalogue)])
    path.write_text(path.read_text().replace('"buoy"', '"nothing"', 1))
    with pytest.raises(ValueError, match="buoy"):
        curation.read_recipe(path)


def test_the_curated_name_keeps_the_buoy_product_and_the_eight_digit_dates():
    assert curation.curated_filename(NAME, "20261201", "0.1") == (
        f"S1C_curated_WV_20261119_20261119_20261201_SV_{PRODUCT}_0.1.parquet")
    assert curation.curated_filename(NAME, "20261201", "0.1",
                                     override_dates=("20261120", "20261125")) == (
        f"S1C_curated_WV_20261120_20261125_20261201_SV_{PRODUCT}_0.1.parquet")


def test_the_sar_date_rule_keeps_the_rows_after_the_date_and_names_the_file_by_them(tmp_path):
    catalogue = build_buoy_catalogue(tmp_path)
    when = [dt.datetime(2026, 11, 18, 23, 0), dt.datetime(2026, 11, 20, 1, 0),
            dt.datetime(2026, 11, 22, 5, 0)]
    with_sar_times(catalogue, when)
    recipe = write_recipe(tmp_path, [("S1C", catalogue)])
    assert curate_dataset.run_curate_recipe(recipe) == 0

    curated = tmp_path / "run" / "curated" / "S1C" / (
        f"S1C_curated_WV_20261120_20261122_20261201_SV_{PRODUCT}_0.1.parquet")
    assert curated.is_file()
    table = pq.read_table(curated)
    assert table["platform_id_buoy"].to_pylist() == ["41041", "41042"]
    assert table["_curation_row"].to_pylist() == [1, 2]
    manifest = json.loads((tmp_path / "run" / "manifest.json").read_text())
    assert (manifest["status"], manifest["input_rows"], manifest["curated_rows"]) == (
        "complete", 3, 2)
    assert [s["id"] for s in manifest["sources"][0]["rules"]] == ["sar_start"]
    assert manifest["sources"][0]["steps"][0]["removed"] == 1


def test_a_catalogue_with_no_row_left_gives_no_file_and_the_run_goes_on(tmp_path):
    first = build_buoy_catalogue(tmp_path)
    with_sar_times(first, [dt.datetime(2026, 11, 20, 1, 0)] * 3)
    second = tmp_path / NAME.replace("_SV_", "_SH_")
    second.write_bytes(first.read_bytes())
    with_sar_times(second, [dt.datetime(2026, 11, 1, 1, 0)] * 3)
    recipe = write_recipe(tmp_path, [("S1C", first), ("S1C", second)])
    assert curate_dataset.run_curate_recipe(recipe) == 0

    files = sorted(p.name for p in (tmp_path / "run" / "curated" / "S1C").glob("*.parquet"))
    assert files == [f"S1C_curated_WV_20261120_20261120_20261201_SV_{PRODUCT}_0.1.parquet"]
    manifest = json.loads((tmp_path / "run" / "manifest.json").read_text())
    by_name = {s["path"].rsplit("/", 1)[1]: s for s in manifest["sources"]}
    empty = by_name[second.name]
    assert (empty["input_rows"], empty["curated_rows"], empty["curated_path"]) == (3, 0, None)
    assert manifest["status"] == "complete" and manifest["curated_rows"] == 3


def test_a_curated_buoy_file_passes_the_dataset_validator_and_keeps_source_buoy(tmp_path):
    catalogue = build_buoy_catalogue(tmp_path)
    recipe = write_recipe(tmp_path, [("S1C", catalogue)],
                          rules=[("sar_start", "SAR acquisitions after 2026-11-18", "2026-11-18")])
    curate_dataset.run_curate_recipe(recipe)
    [curated] = (tmp_path / "run" / "curated" / "S1C").glob("*.parquet")
    report = validate_dataset(curated, "curated")
    assert not [c for c in report.checks if c[0] == "FAIL"], report.checks
    meta = {k.decode(): v.decode() for k, v in pq.read_schema(curated).metadata.items()}
    assert meta["source buoy"] == "CMEMS in situ wave"
    assert meta["source_catalogue_dataset"] == NAME


def test_a_buoy_run_with_a_report_writes_the_document_and_its_figures(tmp_path):
    catalogue = build_buoy_catalogue(tmp_path)
    recipe = write_recipe(tmp_path, [("S1C", catalogue)], extra="report = true")
    assert curate_dataset.run_curate_recipe(recipe, compile_report=False) == 0

    report = tmp_path / "run" / "report"
    tex = (report / "S1_curated_WV_BUOY.tex").read_text()
    assert "wave buoy" in tex and "SWOT" not in tex and "KaRIn" not in tex
    assert "strictly after 2026-11-19 at 00:00 UTC" in tex
    images = report / "images_S1_curated_WV_BUOY"
    for name in ("coverage", "monthly", "distribution", "swh_initial_vs_final"):
        assert (images / f"{name}.png").stat().st_size > 1000
    manifest = json.loads((tmp_path / "run" / "manifest.json").read_text())
    assert manifest["report_tex"].endswith("S1_curated_WV_BUOY.tex")


def test_the_report_names_a_catalogue_that_has_no_curated_file(tmp_path):
    first = build_buoy_catalogue(tmp_path)
    with_sar_times(first, [dt.datetime(2026, 11, 20, 1, 0)] * 3)
    second = tmp_path / NAME.replace("_SV_", "_SH_")
    second.write_bytes(first.read_bytes())
    with_sar_times(second, [dt.datetime(2026, 11, 1, 1, 0)] * 3)
    recipe = write_recipe(tmp_path, [("S1C", first), ("S1C", second)], extra="report = true")
    curate_dataset.run_curate_recipe(recipe, compile_report=False)
    tex = (tmp_path / "run" / "report" / "S1_curated_WV_BUOY.tex").read_text()
    assert "had no row left" in tex and "S1C SH 20261119-20261119" in tex


def test_the_files_of_one_mission_get_distinct_labels_in_the_report(tmp_path):
    first = build_buoy_catalogue(tmp_path)
    with_sar_times(first, [dt.datetime(2026, 11, 20, 1, 0)] * 3)
    second = tmp_path / NAME.replace("_SV_", "_SH_")
    second.write_bytes(first.read_bytes())
    recipe = write_recipe(tmp_path, [("S1C", first), ("S1C", second)], extra="report = true")
    curate_dataset.run_curate_recipe(recipe, compile_report=False)
    tex = (tmp_path / "run" / "report" / "S1_curated_WV_BUOY.tex").read_text()
    assert "S1C SV 2026-11" in tex and "S1C SH 2026-11" in tex


def test_a_report_of_a_run_with_no_curated_file_is_skipped(tmp_path, capsys):
    catalogue = build_buoy_catalogue(tmp_path)
    with_sar_times(catalogue, [dt.datetime(2026, 11, 1, 1, 0)] * 3)
    recipe = write_recipe(tmp_path, [("S1C", catalogue)], extra="report = true")
    assert curate_dataset.run_curate_recipe(recipe, compile_report=False) == 0
    assert "no curated file (no row kept): no report" in capsys.readouterr().out
    assert not (tmp_path / "run" / "report").exists()


def test_the_report_is_rebuilt_from_the_run_folder_with_its_html(tmp_path):
    catalogue = build_buoy_catalogue(tmp_path)
    curate_dataset.run_curate_recipe(write_recipe(tmp_path, [("S1C", catalogue)]))
    assert curate_dataset.main(["--run-dir", str(tmp_path / "run"), "--no-compile",
                                "--html"]) == 0
    report = tmp_path / "run" / "report"
    assert (report / "S1_curated_WV_BUOY.tex").is_file()
    page = (report / "S1_curated_WV_BUOY_0.1.html").read_text()
    assert "Buoy Hs (m)" in page and '"product":"buoy"' in page


def test_the_html_report_counts_what_the_date_rule_removed(tmp_path):
    from soba_reference_repo.reports.html import build_payload

    catalogue = build_buoy_catalogue(tmp_path)
    with_sar_times(catalogue, [dt.datetime(2026, 11, 18, 23, 0), dt.datetime(2026, 11, 20, 1, 0),
                               dt.datetime(2026, 11, 22, 5, 0)])
    curate_dataset.run_curate_recipe(write_recipe(tmp_path, [("S1C", catalogue)]))
    payload = build_payload(tmp_path / "run")
    row = payload["cascade"][0]
    assert (row["input"], row["kept"], row["manifest_kept"]) == (3, 2, 2)
    assert row["rules"][0]["removed"] == 1
    assert payload["data"]["kept"]["ALL"]["n"] == 2
    assert row["catalogue"] == "S1C SV 2026-11"


def test_the_example_recipe_is_a_valid_buoy_recipe(tmp_path):
    import re
    import tomllib
    from pathlib import Path

    text = (Path(__file__).parents[1] / "examples" / "buoy-curation.toml").read_text()
    recipe = tomllib.loads(text)
    assert recipe["reference"] == "buoy"
    folder = tmp_path / "recipes"
    (folder / "data").mkdir(parents=True)
    for item in recipe["catalogues"]:
        name = Path(item["path"]).name
        assert curation.S1_WV_BUOY_NAME_RE.fullmatch(name) and name.startswith(item["mission"])
        (folder / "data" / name).touch()
    text = re.sub(r'"\.\./(data|runs)/', lambda m: f'"{m[1]}/', text)
    (folder / "recipe.toml").write_text(text)
    parsed = curation.read_recipe(folder / "recipe.toml")
    assert len(parsed["catalogues"]) == len(recipe["catalogues"])
    starts = {c["mission"]: c["rules"][0]["clauses"][0][2] for c in recipe["catalogues"]}
    assert starts == {"S1A": "2020-06-30T12:00:00", "S1B": "2020-06-30T12:00:00",
                      "S1C": "2025-05-06", "S1D": "2026-06-03"}


def test_the_mission_must_match_the_file_name(tmp_path):
    catalogue = build_buoy_catalogue(tmp_path)
    with pytest.raises(ValueError, match="mission/filename conflict"):
        curation.read_recipe(write_recipe(tmp_path, [("S1A", catalogue)]))


def test_the_unknown_reference_message_lists_the_supported_ones(tmp_path):
    catalogue = build_buoy_catalogue(tmp_path)
    path = write_recipe(tmp_path, [("S1C", catalogue)])
    path.write_text(path.read_text().replace('"buoy"', '"nothing"', 1))
    with pytest.raises(ValueError, match="supported: swot, scat, altimeter, buoy"):
        curation.read_recipe(path)


def test_a_run_where_every_catalogue_is_empty_completes_with_no_file(tmp_path):
    catalogue = with_sar_times(build_buoy_catalogue(tmp_path), [dt.datetime(2026, 11, 1, 1, 0)] * 3)
    assert curate_dataset.run_curate_recipe(write_recipe(tmp_path, [("S1C", catalogue)])) == 0
    manifest = json.loads((tmp_path / "run" / "manifest.json").read_text())
    assert (manifest["status"], manifest["curated_rows"]) == ("complete", 0)
    assert manifest["sources"][0]["curated_path"] is None
    assert not list((tmp_path / "run" / "curated").glob("*/*.parquet"))


def test_the_html_page_names_a_source_with_no_file(tmp_path):
    from soba_reference_repo.reports.html import build_payload

    first = with_sar_times(build_buoy_catalogue(tmp_path), [dt.datetime(2026, 11, 20, 1, 0)] * 3)
    second = tmp_path / NAME.replace("_SV_", "_SH_")
    second.write_bytes(first.read_bytes())
    with_sar_times(second, [dt.datetime(2026, 11, 1, 1, 0)] * 3)
    curate_dataset.run_curate_recipe(write_recipe(tmp_path, [("S1C", first), ("S1C", second)]))
    files = {f["catalogue"]: f for f in build_payload(tmp_path / "run")["files"]}
    assert files["S1C SH 2026-11"]["file"] == "no file" and files["S1C SH 2026-11"]["rows"] == 0
    assert files["S1C SV 2026-11"]["file"].startswith("S1C_curated_WV_")


def test_an_altimeter_catalogue_with_no_row_left_still_stops_the_run(tmp_path):
    name = ("S1A_coaligned_catalogue_WV_20150319T134347_20251231T192542_20261018T021205_"
            "SV_CMEMS-ALTI-L3-VAVH_1.0.parquet")
    table = pa.table({"sar_time": pa.array([dt.datetime(2026, 1, 1)] * 2, pa.timestamp("us")),
                      "imerg_rainrate": pa.array([1.0, 2.0])})
    pq.write_table(table, tmp_path / name)
    recipe = tmp_path / "recipe.toml"
    recipe.write_text("\n".join([
        'reference = "altimeter"', 'output_dir = "run"', 'production_date = "20261201"',
        'version = "1.0"', "", "[[catalogues]]", 'mission = "S1A"', f'path = "{tmp_path / name}"',
        "[[catalogues.rules]]", 'id = "no_rain"', 'name = "no rain"',
        'clauses = [["imerg_rainrate", "eq", 0]]']))
    with pytest.raises(ValueError, match="no valid sar_time"):
        curate_dataset.run_curate_recipe(recipe)
