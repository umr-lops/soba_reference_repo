"""The recipe's curation boundary preserves raw catalogue data."""

import json
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from test_swot_test import source_row, catalogue_path
from soba_reference_repo.benchmark.swot import apply_quality_filters, read_swot_catalogue

import pytest

from soba_reference_repo import curation


def recipe_text(source, **changes):
    fields = {
        "reference": '"swot"',
        "output_dir": '"output"',
        "production_date": '"20260930"',
        "version": '"0.1"',
    }
    fields.update(changes)
    return "\n".join(f"{key} = {value}" for key, value in fields.items()) + (
        f'\n[[catalogues]]\nmission = "S1A"\npath = "{source}"\n'
    )


def source_path(tmp_path, mission="S1A"):
    path = tmp_path / f"{mission}_coaligned_catalogue_WV_20260101_0.1.parquet"
    path.touch()
    return path


def test_read_recipe_resolves_relative_paths_and_defaults_compile(tmp_path):
    source = source_path(tmp_path)
    recipe = tmp_path / "recipe.toml"
    recipe.write_text(recipe_text(source.name))

    parsed = curation.read_recipe(recipe)

    assert parsed["output_dir"] == tmp_path / "output"
    assert parsed["catalogues"] == [{"mission": "S1A", "path": source, "rules": []}]
    assert parsed["compile"] is False


@pytest.mark.parametrize(
    ("change", "extra", "message"),
    [
        ({"reference": '"alti"'}, "", "reference"),
        ({"production_date": '"20260230"'}, "", "production_date"),
        ({"production_date": '"2026-09-30"'}, "", "production_date"),
        ({"version": '"v1"'}, "", "version"),
        ({"surprise": '"x"'}, "", "unknown"),
        ({}, '[[catalogues]]\nmission = "S1A"\npath = "other.parquet"\n', "duplicate"),
        ({}, '[[catalogues]]\nmission = "S1B"\npath = "absent.parquet"\n', "missing"),
        ({}, '[[catalogues.rules]]\nid = "sea_proxy"\nwrong = 4\n', "unknown"),
        ({}, '[[catalogues.rules]]\nid = "sea_proxy"\nclauses = [["x", "bad", 1]]\n', "operation"),
        ({}, '[[catalogues]]\nmission = "S1B"\npath = "other.parquet"\n', "missing"),
    ],
)
def test_read_recipe_rejects_invalid_configuration(tmp_path, change, extra, message):
    source = source_path(tmp_path)
    recipe = tmp_path / "recipe.toml"
    recipe.write_text(recipe_text(source.name, **change) + extra)
    with pytest.raises((ValueError, FileNotFoundError), match=message):
        curation.read_recipe(recipe)


def test_read_recipe_rejects_mission_filename_conflict(tmp_path):
    source = source_path(tmp_path, "S1C")
    recipe = tmp_path / "recipe.toml"
    recipe.write_text(recipe_text(source.name))
    with pytest.raises(ValueError, match="mission"):
        curation.read_recipe(recipe)


def test_read_recipe_rejects_existing_output_even_if_empty(tmp_path):
    source = source_path(tmp_path)
    (tmp_path / "output").mkdir()
    recipe = tmp_path / "recipe.toml"
    recipe.write_text(recipe_text(source.name))
    with pytest.raises(FileExistsError, match="output"):
        curation.read_recipe(recipe)


def test_resolve_s1c_override_does_not_change_s1a():
    base = curation.resolve_rules([])
    altered = curation.resolve_rules([
        {"id": "imerg_rain", "clauses": [["max_rainrate_IMERG", "le", 0.1]]},
        {"id": "classification_present", "enabled": False},
        {"id": "extra", "name": "extra quality", "clauses": [["extra", "present"]]},
    ])
    ids = [rule["id"] for rule in base]
    assert ids == ["sea_proxy", "no_dynamic_ice", "time_present", "karin_positive",
                   "ocn_positive", "altimeter_positive", "ww3_positive",
                   "classification_present", "time_under_two_hours", "full_overlap",
                   "imerg_rain", "no_swot_rain_flag", "accepted_classes"]
    assert [rule["id"] for rule in altered] == ids + ["extra"]
    assert base[10]["clauses"] == [["max_rainrate_IMERG", "le", 0]]
    assert altered[10]["clauses"] == [["max_rainrate_IMERG", "le", 0.1]]
    assert base[7]["enabled"] is True
    assert altered[7]["enabled"] is False


@pytest.mark.parametrize("overrides", [
    [{"id": "extra", "clauses": [["x", "present"]]}],
    [{"id": "extra", "name": "extra"}],
    [{"id": "sea_proxy"}, {"id": "sea_proxy"}],
    [{"id": "sea_proxy", "clauses": [["x", "bad", 1]]}],
    [{"id": "imerg_rain", "clauses": [["max_rainrate_IMERG", "le", float("nan")]]}],
])
def test_resolve_rules_rejects_invalid_overrides(overrides):
    with pytest.raises(ValueError):
        curation.resolve_rules(overrides)


def test_curate_applies_conditions_in_order_and_preserves_input():
    raw = pd.DataFrame([source_row(max_rainrate_IMERG=0), source_row(max_rainrate_IMERG=0.1)])
    original = raw.copy(deep=True)
    selected, steps = curation.curate_frame(raw, curation.resolve_rules([]))
    assert selected.index.tolist() == [0]
    assert steps[10]["removed"] == 1
    assert steps[10]["remaining"] == 1
    assert len(steps) == 13
    pd.testing.assert_frame_equal(raw, original)


@pytest.mark.parametrize(
    ("ecmwf", "scat", "expected"),
    [(359, 1, True), (1, 359, True), (0, 30, True), (0, 30.01, False),
     (0, 180, False), (360, 0, True)],
)
def test_angle_difference_filter_handles_circular_wind_directions(ecmwf, scat, expected):
    frame = pd.DataFrame({"ecmwf": [ecmwf], "scat": [scat]})
    result = curation.clause_mask(frame, ["ecmwf", "angle_diff_le", ["scat", 30]])
    assert bool(result.iloc[0]) is expected


def test_angle_difference_filter_excludes_nonfinite_values():
    frame = pd.DataFrame({"ecmwf": [float("nan")], "scat": [0]})
    result = curation.clause_mask(frame, ["ecmwf", "angle_diff_le", ["scat", 30]])
    assert not bool(result.iloc[0])


def test_angle_difference_filter_rejects_tolerance_over_half_circle():
    with pytest.raises(ValueError, match="invalid filter operation"):
        curation._validate_clause(["ecmwf", "angle_diff_le", ["scat", 181]])


def test_curate_disabled_rule_skips_missing_column_and_logs_zero_removals():
    rules = curation.resolve_rules([{"id": "classification_present", "enabled": False}])
    frame = pd.DataFrame([source_row()]).drop(columns="prob_1")
    kept, steps = curation.curate_frame(frame, rules)
    assert len(kept) == 1
    assert steps[7]["status"] == "disabled"
    assert steps[7]["removed"] == 0


def test_curate_rejects_missing_enabled_column_on_empty_frame():
    frame = pd.DataFrame(columns=["another"])
    with pytest.raises(ValueError, match="missing filter column"):
        curation.curate_frame(frame, curation.resolve_rules([]))


def test_default_rules_match_current_thirteen_filter_verdicts(tmp_path):
    invalid = [{"oswLandCoverage": 1}, {"sar_distance_to_coast": 0},
               {"swot_dynamic_ice_flag": 1}, {"ref_time_delta": None},
               {"ref_mean_hs_karin": 0}, {"oswTotalHs": 0},
               {"ref_hs_alti_closest": 0}, {"ww3_hs": 0},
               {"prob_1": -1}, {"ref_time_delta": 7200},
               {"overlap_pct": 99}, {"max_rainrate_IMERG": 0.1},
               {"swot_rain_flag": 1}, {"class_1": "SI"}]
    path = tmp_path / Path(catalogue_path("S1A")).name
    raw = pd.DataFrame([source_row(), *(source_row(**change) for change in invalid)])
    raw.to_parquet(path, index=False)
    actual, steps = curation.curate_frame(raw, curation.resolve_rules([]))
    legacy, old_steps = apply_quality_filters(read_swot_catalogue(path))
    assert actual.index.tolist() == legacy.index.tolist() == [0]
    assert [step["removed"] for step in steps] == [step["removed"] for step in old_steps]


def test_curated_filename_retains_catalogue_identity_with_run_date_and_version():
    source = (
        "S1A_coaligned_catalogue_WV_20190116_20260629_20260908_"
        "SV_KNMI-HSCAT-HY2-25km_0.2.parquet"
    )
    assert curation.curated_filename(source, "20261014", "1.0") == (
        "S1A_curated_WV_20190116_20260629_20261014_"
        "SV_KNMI-HSCAT-HY2-25km_1.0.parquet"
    )


def test_curated_filename_overrides_dates_with_real_sar_bounds():
    source = (
        "S1A_coaligned_catalogue_WV_20190116_20260629_20260908_"
        "SV_KNMI-HSCAT-HY2-25km_0.2.parquet"
    )
    name = curation.curated_filename(
        source, "20261105", "2.0", override_dates=("20200512", "20260629")
    )
    assert name == (
        "S1A_curated_WV_20200512_20260629_20261105_"
        "SV_KNMI-HSCAT-HY2-25km_2.0.parquet"
    )


def test_curated_sar_bounds_uses_first_and_last_real_sar_time():
    frame = pd.DataFrame({"sar_time": [
        pd.Timestamp("2020-05-12 00:00:00", tz="UTC"),
        pd.Timestamp("2026-06-29 23:59:59", tz="UTC"),
        pd.Timestamp("2021-01-01", tz="UTC"),
    ]})
    assert curation.curated_sar_bounds(frame) == ("20200512", "20260629")


def test_curated_sar_bounds_requires_sar_time():
    with pytest.raises(ValueError, match="missing sar_time"):
        curation.curated_sar_bounds(pd.DataFrame({"x": [1]}))


@pytest.mark.parametrize("source,date,version", [
    ("S1A_coaligned_catalogue_WV_sample.parquet", "20261014", "1.0"),
    ("S1A_coaligned_catalogue_WV_20260230_20260301_20260302_SV_PRODUCT_0.1.parquet",
     "20261014", "1.0"),
    ("S1A_coaligned_catalogue_WV_20260302_20260301_20260303_SV_PRODUCT_0.1.parquet",
     "20261014", "1.0"),
    ("S1A_coaligned_catalogue_WV_20260101_20260131_20260201_SV_PRODUCT_0.1.parquet",
     "20260230", "1.0"),
    ("S1A_coaligned_catalogue_WV_20260101_20260131_20260201_SV_PRODUCT_0.1.parquet",
     "20261014", "v1"),
])
def test_curated_filename_rejects_invalid_names_dates_and_versions(source, date, version):
    with pytest.raises(ValueError):
        curation.curated_filename(source, date, version)


def test_curated_parquet_keeps_source_schema_and_original_row_ordinals(tmp_path):
    source = tmp_path / Path(catalogue_path("S1A")).name
    target = tmp_path / "curated.parquet"
    original = pa.Table.from_pandas(pd.DataFrame([
        source_row(max_rainrate_IMERG=0.1), source_row(max_rainrate_IMERG=0),
    ]), preserve_index=False).replace_schema_metadata({b"source": b"keep"})
    pq.write_table(original, source)
    ledger = curation.write_curated(source, target, curation.resolve_rules([]), "S1A")
    saved = pq.read_table(target)
    assert list(saved.schema)[:len(original.schema)] == list(original.schema)
    # The catalogue metadata is kept; the spec global attributes are added (#58, #59).
    meta = {k.decode(): v.decode() for k, v in saved.schema.metadata.items()}
    assert meta["source"] == "keep"
    assert meta["source_catalogue_dataset"] == source.name
    assert meta["library used to produce the parquet"] == "soba_reference_repo"
    assert {"source ancillary datasets", "library version", "creation date"} <= set(meta)
    assert saved.column_names == original.column_names + ["_curation_mission", "_curation_row"]
    assert saved.column("_curation_mission").to_pylist() == ["S1A"]
    assert saved.column("_curation_row").to_pylist() == [1]
    assert saved.schema.field("_curation_row").type == pa.int64()
    assert ledger["input_rows"] == 2
    assert ledger["curated_rows"] == 1
    assert ledger["steps"][10]["removed"] == 1


def test_curated_parquet_records_recipe_attribute(tmp_path):
    source = tmp_path / Path(catalogue_path("S1A")).name
    target = tmp_path / "curated.parquet"
    original = pa.Table.from_pandas(
        pd.DataFrame([source_row(max_rainrate_IMERG=0)]), preserve_index=False
    )
    pq.write_table(original, source)
    recipe_file = tmp_path / "recipe.toml"
    recipe_file.write_text("reference = \"scat\"\n")
    context = {
        "recipe_path": str(recipe_file),
        "dataset_version": "2.0",
        "production_date": "20261105",
    }
    curation.write_curated(
        source, target, curation.resolve_rules([]), "S1A", context=context
    )
    saved = pq.read_table(target)
    meta = saved.schema.metadata or {}
    assert meta[b"recipe_path"] == str(Path(recipe_file).resolve()).encode()
    assert meta[b"dataset_version"] == b"2.0"
    assert meta[b"production_date"] == b"20261105"


def test_curated_rejects_reserved_fields_without_writing(tmp_path):
    source, target = tmp_path / "source.parquet", tmp_path / "target.parquet"
    pq.write_table(pa.table({"x": [1], "_curation_row": [0]}), source)
    with pytest.raises(ValueError, match="reserved"):
        curation.write_curated(source, target, [], "S1A")
    assert not target.exists()


def test_merge_reads_saved_curated_files_in_mission_order(tmp_path):
    paths = {}
    for mission, ordinal in (("S1C", 3), ("S1A", 1)):
        path = tmp_path / f"{mission}.parquet"
        pq.write_table(pa.table({"x": [ordinal], "_curation_mission": [mission],
                                 "_curation_row": pa.array([ordinal], type=pa.int64())}), path)
        paths[mission] = path
    merged = tmp_path / "merged.parquet"
    result = curation.merge_curated(paths, merged)
    table = pq.read_table(merged)
    assert result == merged
    assert table.column("x").to_pylist() == [1, 3]
    assert table.column("_curation_mission").to_pylist() == ["S1A", "S1C"]
    assert table.column("_curation_row").to_pylist() == [1, 3]


def test_merge_rejects_incompatible_saved_schema_before_write(tmp_path):
    paths = {}
    for mission, values in (("S1A", pa.array([1])), ("S1C", pa.array(["1"]))):
        path = tmp_path / f"{mission}.parquet"
        pq.write_table(pa.table({"x": values}), path)
        paths[mission] = path
    merged = tmp_path / "merged.parquet"
    with pytest.raises(ValueError, match="schema"):
        curation.merge_curated(paths, merged)
    assert not merged.exists()


def test_date_lt_filters_strictly_before_midnight_utc():
    frame = pd.DataFrame({
        "time": pd.to_datetime([
            "2024-11-24T23:59:59Z",
            "2024-11-25T00:00:00Z",
            "2024-11-25T10:00:00Z",
            "2024-11-25T01:00:00+02:00",
            None,
        ], utc=True)
    })
    clause = ["time", "date_lt", "2024-11-25"]

    curation._validate_clause(clause)
    result = curation.clause_mask(frame, clause)

    assert result.tolist() == [True, False, False, True, False]


@pytest.mark.parametrize("date", ["2024-2-01", "2024-02-30", "tomorrow"])
def test_date_lt_rejects_invalid_date(date):
    with pytest.raises(ValueError, match="date_lt"):
        curation._validate_clause(["time", "date_lt", date])


@pytest.mark.parametrize(
    ("alti", "ww3", "expected"),
    [
        (1.0, 1.0, True),
        (1.29, 1.0, True),   # +29 %
        (1.30, 1.0, True),   # +30 % (le: kept)
        (1.31, 1.0, False),  # +31 % (rejected)
        (0.70, 1.0, True),   # -30 %
        (0.69, 1.0, False),  # -31 %
        (2.5, 2.0, True),    # +25 %
        (float("nan"), 1.0, False),
        (1.0, float("nan"), False),
        (1.0, 0.0, False),   # non-positive reference: rejected
        (1.0, -0.5, False),  # non-positive reference: rejected
    ],
)
def test_rel_diff_le_uses_relative_difference_against_reference(alti, ww3, expected):
    frame = pd.DataFrame({"alti": [alti], "ww3": [ww3]})
    result = curation.clause_mask(frame, ["alti", "rel_diff_le", ["ww3", 0.30]])
    assert bool(result.iloc[0]) is expected


def test_rel_diff_le_rejects_invalid_tolerance():
    for bad in (["alti", "rel_diff_le", ["ww3", -0.1]],
                ["alti", "rel_diff_le", ["ww3", float("nan")]],
                ["alti", "rel_diff_le", ["ww3"]]):
        with pytest.raises(ValueError, match="invalid filter operation"):
            curation._validate_clause(bad)


def _window_frame(times, fnames):
    return pd.DataFrame({"sar_time": pd.to_datetime(times, utc=True),
                         "fname": fnames})


def test_not_in_window_for_rejects_matching_altimeter_inside_window():
    frame = _window_frame(
        ["2020-06-01T10:00:00Z", "2023-02-19T09:00:00Z", "2024-06-01T10:00:00Z"],
        [
            "global_vavh_l3_rt_cfo_20200601T090000_20200601T120000_20200602T000000.nc",
            "global_vavh_l3_rt_h2b_20230219T090000_20230219T120000_20230220T220742.nc",
            "global_vavh_l3_rt_cfo_20240601T090000_20240601T120000_20240602T000000.nc",
        ],
    )
    clause = ["fname", "not_in_window_for",
              ["sar_time", ["global_vavh_l3_rt_cfo_"], "2019-01-01", "2024-01-01"]]
    curation._validate_clause(clause)
    result = curation.clause_mask(frame, clause)
    assert result.tolist() == [False, True, True]


def test_not_in_window_for_covers_cci_and_cmems_names_together():
    frame = _window_frame(
        ["2020-06-01T10:00:00Z", "2020-06-01T11:00:00Z",
         "2020-06-01T12:00:00Z", "2023-02-19T10:00:00Z"],
        [
            "SEASTATE-L2P-SWH-CFOSAT-20200601T100000-fv01.nc",
            "global_vavh_l3_rt_cfo_20200601T090000_20200601T120000_20200602T000000.nc",
            "SEASTATE-L2P-SWH-CryoSat-2-20200601T120000-fv01.nc",
            "SEASTATE-L2P-SWH-CFOSAT-20230219T100000-fv01.nc",
        ],
    )
    clause = ["fname", "not_in_window_for",
              ["sar_time", ["SEASTATE-L2P-SWH-CFOSAT-", "global_vavh_l3_rt_cfo_"],
               "2019-01-01", "2024-01-01"]]
    result = curation.clause_mask(frame, clause)
    assert result.tolist() == [False, False, True, False]


def test_not_in_window_for_is_half_open_and_keeps_missing_times():
    frame = _window_frame(
        ["2023-02-18T23:59:59Z", "2023-02-19T00:00:00Z",
         "2023-02-19T23:59:59Z", "2023-02-20T00:00:00Z", None],
        [
            "global_vavh_l3_rt_h2b_20230219T000000_20230219T030000_20230220T220753.nc",
            "global_vavh_l3_rt_h2b_20230219T060000_20230219T090000_20230220T220755.nc",
            "global_vavh_l3_rt_h2b_20230219T210000_20230220T000000_20230220T220757.nc",
            "global_vavh_l3_rt_h2b_20230220T000000_20230220T030000_20230220T220759.nc",
            "global_vavh_l3_rt_h2b_20230219T060000_20230219T090000_20230220T220755.nc",
        ],
    )
    clause = ["fname", "not_in_window_for",
              ["sar_time", ["global_vavh_l3_rt_h2b_"], "2023-02-19", "2023-02-20"]]
    result = curation.clause_mask(frame, clause)
    assert result.tolist() == [True, False, False, True, True]


@pytest.mark.parametrize("window", [
    ["sar_time", ["global_vavh_l3_rt_cfo_"], "2024-01-01", "2019-01-01"],
    ["sar_time", [], "2019-01-01", "2024-01-01"],
    ["sar_time", ["["], "2019-01-01", "2024-01-01"],          # invalid regex
    ["sar_time", ["global_vavh_l3_rt_cfo_"], "2024-02-30", "2024-01-01"],
    ["sar_time", ["global_vavh_l3_rt_cfo_"], "2024/01/01", "2024-01-01"],
])
def test_not_in_window_for_rejects_invalid_windows(window):
    with pytest.raises(ValueError, match="invalid filter operation"):
        curation._validate_clause(["fname", "not_in_window_for", window])


def test_not_in_window_for_raises_on_missing_time_column():
    frame = pd.DataFrame({"fname": ["global_vavh_l3_rt_cfo_x.nc"]})
    with pytest.raises(ValueError, match="missing filter column"):
        curation.clause_mask(frame, ["fname", "not_in_window_for",
                                     ["sar_time", ["cfo"], "2019-01-01", "2024-01-01"]])


def test_not_in_rejects_listed_and_missing_strings():
    frame = pd.DataFrame({"sar_safe_slc": ["S1A_WV_SLC__1SSV_X.SAFE", "UNKNOWN", "", None]})
    clause = ["sar_safe_slc", "not_in", ["UNKNOWN", ""]]
    curation._validate_clause(clause)
    assert curation.clause_mask(frame, clause).tolist() == [True, False, False, False]


def test_not_in_numeric():
    frame = pd.DataFrame({"flag": [0, 1, 2, None]})
    mask = curation.clause_mask(frame, ["flag", "not_in", [1, 2]])
    assert mask.tolist() == [True, False, False, False]


@pytest.mark.parametrize("bad", [["c", "not_in", []], ["c", "not_in", "UNKNOWN"],
                                 ["c", "not_in", ["a", 1]]])
def test_not_in_rejects_invalid_operands(bad):
    with pytest.raises(ValueError):
        curation._validate_clause(bad)


def _attributes(name, metadata, columns):
    table = pa.table({c: ["x"] for c in columns})
    return curation.curated_global_attributes(Path("/d") / name, metadata, table, "20261127")


def test_curated_global_attributes_from_a_coalign_catalogue_keep_its_keys():
    meta = {b"source alti": b"Jason-3 altimeter", b"source ancillary datasets": b"wind: ECMWF",
            b"library version": b"v0.3.0"}
    name = ("S1A_coaligned_catalogue_WV_20261123_20261124_20261127_SV_CMEMS-WAV-L3-ALTI-TAC_"
            "0.1.parquet")
    attrs = _attributes(name, meta, ["primary_key"])
    assert attrs["source_catalogue_dataset"] == name
    assert attrs["source alti"] == "Jason-3 altimeter"
    assert attrs["source ancillary datasets"] == "wind: ECMWF"
    assert attrs["library used to produce the parquet"] == "soba_reference_repo"
    assert attrs["creation date"] == "20261127"
    assert attrs["source catalogue library version"] == "v0.3.0"


def test_curated_global_attributes_from_older_catalogues():
    """SWOT (source_ref), HSCAT (utils_meta attrs) and altimeter (none) catalogues of 2026-09."""
    swot = _attributes(
        "S1A_coaligned_catalogue_WV_20230327_20260629_20260902_SV_"
        "PODAAC-SWOT-KARIN-L2-WINDWAVE-D0_0.1.parquet",
        {b"source_ref": b"PODAAC SWOT Karin L2 WindWave PGD0 and PID0 (D0)"}, ["prob_1"])
    assert swot["source swot"] == "PODAAC SWOT Karin L2 WindWave PGD0 and PID0 (D0)"
    assert swot["source ancillary datasets"] == "none"
    hscat = _attributes(
        "S1A_coaligned_catalogue_WV_20190116_20260629_20260908_SV_KNMI-HSCAT-HY2-25km_0.2.parquet",
        {b"utils_meta": json.dumps({"attrs": {"source ref": "HY-2B/HY-2C/HY-2D 25km KNMI"}})
         .encode()}, ["ecmwf_wind_speed", "class"])
    assert hscat["source scat"] == "HY-2B/HY-2C/HY-2D 25km KNMI"
    assert hscat["source ancillary datasets"] == (
        "class: TenGeoP SAR Sentinel-1 surface roughness classification, "
        "wind: ECMWF operational forecast 10 m wind")
    alti = _attributes(
        "S1A_coaligned_catalogue_WV_20150319T134347_20251231T192542_20261117T175723_SV_"
        "CCI-SEASTATE_ALTI_L2P-V5_5.0.parquet", {}, ["imerg_rainrate", "ww3_swh"])
    assert alti["source alti"] == "CCI-SEASTATE_ALTI_L2P-V5"
    assert alti["source ancillary datasets"] == (
        "rain: IMERG NASA GPM rain rate, sea state: WAVEWATCH III")
    assert "source catalogue library version" not in alti
