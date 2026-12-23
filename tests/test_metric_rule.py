"""The ``metric_abs_lt`` rule: drop the groups (buoy and year) whose bias or RMSE is too large."""

import json
import shutil

import pandas as pd
import pyarrow.parquet as pq
import pytest
from test_curate_buoy import PRODUCT, build_buoy_catalogue, with_sar_times  # noqa: F401

from soba_reference_repo import curate_dataset, curation

GROUP_BY = ["platform_id_buoy", "ref_time:year"]
BIAS = ["swh_buoy", "metric_abs_lt", ["ww3", "bias", 0.45]]
RMSE = ["swh_buoy", "metric_abs_lt", ["ww3", "rmse", 0.45]]


def write_table(path, rows):
    frame = pd.DataFrame(rows, columns=["platform_id_buoy", "ref_time_year", "count",
                                        "bias", "rmse"])
    frame.to_parquet(path, index=False)
    return path


def tables(tmp_path, rows, untested="keep", min_count=30):
    write_table(tmp_path / "table.parquet", rows)
    spec = {"path": "table.parquet", "group_by": GROUP_BY, "untested": untested,
            "min_count": min_count}
    specs = curation._read_metric_table_specs({"ww3": spec}, tmp_path / "recipe.toml")
    return curation.load_metric_tables(specs)


def frame(*records):
    return pd.DataFrame(records, columns=["platform_id_buoy", "ref_time", "swh_buoy"])


ROWS = [
    ("A", 2025, 100, 0.10, 0.20),
    ("B", 2025, 100, -0.60, 0.30),
    ("C", 2025, 100, 0.00, 0.90),
    ("D", 2025, 10, 5.00, 5.00),
]
CATALOGUE = frame(
    ("A", "2025-03-01", 1.0), ("B", "2025-03-01", 1.0), ("C", "2025-03-01", 1.0),
    ("D", "2025-03-01", 1.0), ("E", "2025-03-01", 1.0), ("A", "2024-12-31", 1.0),
)


def curate(tmp_path, clauses, untested="keep", rows=ROWS):
    rules = [{"id": "ww3_agreement", "name": "Agreement with WW3", "clauses": clauses}]
    context = {"metric_tables": tables(tmp_path, rows, untested)}
    kept, steps = curation.curate_frame(CATALOGUE.copy(), rules, context)
    return kept, steps[0]


def test_a_group_with_a_bias_over_the_threshold_is_dropped_whatever_its_sign(tmp_path):
    kept, step = curate(tmp_path, [BIAS])
    assert kept.platform_id_buoy.tolist() == ["A", "C", "D", "E", "A"]
    assert step["ww3_bias_rejected_rows"] == 1 and step["ww3_bias_rejected_groups"] == 1


def test_both_metrics_must_pass_and_a_group_untested_is_kept_when_the_table_says_keep(tmp_path):
    kept, step = curate(tmp_path, [BIAS, RMSE])
    # B fails the bias, C the RMSE; D has 10 days (< 30), E and A/2024 are not in the table
    assert kept.platform_id_buoy.tolist() == ["A", "D", "E", "A"]
    assert (step["before"], step["remaining"], step["removed"]) == (6, 4, 2)
    assert step["ww3_bias_tested_rows"] == 3 and step["ww3_bias_untested_rows"] == 3
    assert step["ww3_rmse_rejected_rows"] == 1


def test_untested_groups_are_dropped_when_the_table_says_drop(tmp_path):
    kept, _ = curate(tmp_path, [BIAS, RMSE], untested="drop")
    assert kept.platform_id_buoy.tolist() == ["A"]
    assert kept.ref_time.tolist() == ["2025-03-01"]


def test_the_group_year_is_the_year_of_the_time_column(tmp_path):
    kept, _ = curate(tmp_path, [BIAS, RMSE], untested="drop")
    assert "2024-12-31" not in kept.ref_time.tolist()


def test_the_threshold_is_strict(tmp_path):
    only_a = frame(("A", "2025-03-01", 1.0))
    rule = [{"id": "r", "name": "r", "clauses": [BIAS]}]
    at_threshold = {"metric_tables": tables(tmp_path, [("A", 2025, 100, 0.45, 0.10)])}
    assert len(curation.curate_frame(only_a, rule, at_threshold)[0]) == 0
    below = {"metric_tables": tables(tmp_path, [("A", 2025, 100, 0.449, 0.10)])}
    assert len(curation.curate_frame(only_a, rule, below)[0]) == 1


def test_a_row_with_no_time_is_untested(tmp_path):
    rows = [("A", 2025, 100, 5.0, 5.0)]
    undated = frame(("A", None, 1.0))
    rule = [{"id": "r", "name": "r", "clauses": [BIAS]}]
    context = {"metric_tables": tables(tmp_path, rows)}
    assert len(curation.curate_frame(undated, rule, context)[0]) == 1
    context = {"metric_tables": tables(tmp_path, rows, untested="drop")}
    assert len(curation.curate_frame(undated, rule, context)[0]) == 0


def test_the_rule_needs_the_tables_of_the_context(tmp_path):
    rule = [{"id": "r", "name": "r", "clauses": [BIAS]}]
    with pytest.raises(ValueError, match="not loaded"):
        curation.curate_frame(CATALOGUE.copy(), rule, {})


@pytest.mark.parametrize("operand", [
    ["ww3", "bias"], ["ww3", "bias", 0], ["ww3", "bias", -1], ["ww3", "bias", "0.45"],
    ["ww3", "bias", float("inf")], ["", "bias", 0.45], ["ww3", "", 0.45], "ww3",
])
def test_a_malformed_operand_is_refused(operand):
    with pytest.raises(ValueError, match="invalid filter operation"):
        curation._validate_clause(["swh_buoy", "metric_abs_lt", operand])


@pytest.mark.parametrize("spec, message", [
    ({"group_by": GROUP_BY}, "missing keys"),
    ({"group_by": GROUP_BY, "untested": "maybe"}, "untested must be"),
    ({"group_by": GROUP_BY, "untested": "keep", "min_count": 0}, "min_count"),
    ({"group_by": [], "untested": "keep"}, "group_by"),
    ({"group_by": ["ref_time:month"], "untested": "keep"}, "group_by"),
    ({"group_by": ["a", "a"], "untested": "keep"}, "group_by"),
    ({"group_by": GROUP_BY, "untested": "keep", "extra": 1}, "unknown keys"),
])
def test_a_malformed_table_setting_is_refused(tmp_path, spec, message):
    write_table(tmp_path / "table.parquet", ROWS)
    with pytest.raises(ValueError, match=message):
        curation._read_metric_table_specs({"ww3": {"path": "table.parquet", **spec}},
                                          tmp_path / "recipe.toml")


def test_a_missing_table_file_is_named(tmp_path):
    with pytest.raises(FileNotFoundError, match="nothing.parquet"):
        curation._read_metric_table_specs(
            {"ww3": {"path": "nothing.parquet", "group_by": GROUP_BY, "untested": "keep"}},
            tmp_path / "recipe.toml")


def test_a_table_without_its_key_columns_or_with_a_repeated_group_is_refused(tmp_path):
    spec = {"ww3": {"path": "table.parquet", "group_by": GROUP_BY, "untested": "keep"}}
    pd.DataFrame({"platform_id_buoy": ["A"], "count": [5]}).to_parquet(tmp_path / "table.parquet")
    specs = curation._read_metric_table_specs(spec, tmp_path / "recipe.toml")
    with pytest.raises(ValueError, match="no column"):
        curation.load_metric_tables(specs)
    write_table(tmp_path / "table.parquet", ROWS + [ROWS[0]])
    with pytest.raises(ValueError, match="twice"):
        curation.load_metric_tables(specs)


def test_a_rule_naming_an_unknown_metric_stops_before_any_output(tmp_path):
    loaded = tables(tmp_path, ROWS)
    rule = [{"id": "r", "name": "r", "clauses": [["swh_buoy", "metric_abs_lt", ["ww3", "r", 1]]]}]
    with pytest.raises(ValueError, match="no metric 'r'"):
        curation.check_metric_clauses(rule, loaded)
    with pytest.raises(ValueError, match="no metric 'count'"):
        curation.check_metric_clauses(
            [{"id": "r", "name": "r",
              "clauses": [["swh_buoy", "metric_abs_lt", ["ww3", "count", 1]]]}], loaded)


def recipe_with_table(tmp_path, catalogue, rules_toml, table_toml):
    text = f"""reference = "buoy"
output_dir = "run"
production_date = "20261201"
version = "0.2"

{table_toml}
[[catalogues]]
mission = "S1C"
path = "{catalogue}"

{rules_toml}
"""
    path = tmp_path / "recipe.toml"
    path.write_text(text)
    return path


RULE = """[[catalogues.rules]]
id = "ww3_agreement"
name = "Hs agrees with WW3 (bias and RMSE of the buoy-year below 0.45 m)"
clauses = [["swh_buoy", "metric_abs_lt", ["ww3", "bias", 0.45]],
           ["swh_buoy", "metric_abs_lt", ["ww3", "rmse", 0.45]]]
"""
TABLE = """[metric_tables.ww3]
path = "table.parquet"
group_by = ["platform_id_buoy", "ref_time:year"]
min_count = 30
untested = "keep"
"""


def test_a_run_applies_the_rule_and_records_the_table_in_the_manifest(tmp_path):
    catalogue = build_buoy_catalogue(tmp_path)
    source = pq.read_table(catalogue).to_pandas()
    year = int(pd.to_datetime(source.ref_time).dt.year.iloc[0])
    ids = sorted(source.platform_id_buoy.unique())
    assert len(ids) == 3
    write_table(tmp_path / "table.parquet", [
        (ids[0], year, 100, 0.9, 0.9), (ids[1], year, 100, 0.1, 0.1)])
    recipe = recipe_with_table(tmp_path, catalogue, RULE, TABLE)
    assert curate_dataset.run_curate_recipe(recipe) == 0

    manifest = json.loads((tmp_path / "run" / "manifest.json").read_text())
    assert (manifest["status"], manifest["input_rows"], manifest["curated_rows"]) == (
        "complete", 3, 2)
    step = manifest["sources"][0]["steps"][0]
    assert step["id"] == "ww3_agreement" and step["removed"] == 1
    assert step["ww3_bias_rejected_groups"] == 1 and step["ww3_bias_untested_rows"] == 1
    info = manifest["metric_tables"]["ww3"]
    assert info["rows"] == 2 and len(info["sha256"]) == 64 and info["untested"] == "keep"
    curated = next((tmp_path / "run" / "curated").rglob("*.parquet"))
    assert sorted(pq.read_table(curated)["platform_id_buoy"].to_pylist()) == ids[1:]
    assert (tmp_path / "run" / "recipe.toml").is_file()


def test_a_recipe_rule_without_its_table_is_refused_when_the_recipe_is_read(tmp_path):
    catalogue = build_buoy_catalogue(tmp_path)
    recipe = recipe_with_table(tmp_path, catalogue, RULE, "")
    with pytest.raises(ValueError, match=r"no \[metric_tables.ww3\]"):
        curation.read_recipe(recipe)
    assert not (tmp_path / "run").exists()


def test_a_run_whose_rule_names_an_unknown_metric_writes_nothing(tmp_path):
    catalogue = build_buoy_catalogue(tmp_path)
    write_table(tmp_path / "table.parquet", ROWS)
    rule = RULE.replace('"rmse"', '"r2"')
    recipe = recipe_with_table(tmp_path, catalogue, rule, TABLE)
    with pytest.raises(ValueError, match="no metric 'r2'"):
        curate_dataset.run_curate_recipe(recipe)
    assert not (tmp_path / "run").exists()


def test_the_table_path_is_relative_to_the_recipe(tmp_path):
    catalogue = build_buoy_catalogue(tmp_path)
    (tmp_path / "tables").mkdir()
    write_table(tmp_path / "tables" / "t.parquet", ROWS)
    recipe = recipe_with_table(tmp_path, catalogue, RULE,
                               TABLE.replace('"table.parquet"', '"tables/t.parquet"'))
    assert curation.read_recipe(recipe)["metric_tables"]["ww3"]["path"] == (
        tmp_path / "tables" / "t.parquet")
    shutil.rmtree(tmp_path / "tables")
    with pytest.raises(FileNotFoundError):
        curation.read_recipe(recipe)


def test_the_v02_example_recipe_is_valid(tmp_path):
    import re
    import tomllib
    from pathlib import Path

    text = (Path(__file__).parents[1] / "examples" / "buoy-curation-0.2.toml").read_text()
    recipe = tomllib.loads(text)
    folder = tmp_path / "recipes"
    (folder / "data").mkdir(parents=True)
    (folder / "data" / "buoy_year_swh_vs_ww3_0.1.parquet").touch()
    for item in recipe["catalogues"]:
        (folder / "data" / Path(item["path"]).name).touch()
    text = re.sub(r'"\.\./(data|runs)/', lambda m: f'"{m[1]}/', text)
    (folder / "recipe.toml").write_text(text)
    parsed = curation.read_recipe(folder / "recipe.toml")
    assert [c["mission"] for c in parsed["catalogues"]] == ["S1A", "S1B", "S1C", "S1D"]
    assert [rule["id"] for rule in parsed["catalogues"][0]["rules"]] == [
        "sar_start", "ww3_agreement"]
    assert parsed["metric_tables"]["ww3"]["min_count"] == 30


def test_the_html_report_replays_the_rule_with_the_recorded_table(tmp_path):
    from soba_reference_repo.html_report import build_payload

    catalogue = build_buoy_catalogue(tmp_path)
    source = pq.read_table(catalogue).to_pandas()
    year = int(pd.to_datetime(source.ref_time).dt.year.iloc[0])
    ids = sorted(source.platform_id_buoy.unique())
    table = write_table(tmp_path / "table.parquet", [
        (ids[0], year, 100, 0.9, 0.9), (ids[1], year, 100, 0.1, 0.1)])
    curate_dataset.run_curate_recipe(recipe_with_table(tmp_path, catalogue, RULE, TABLE))
    row = build_payload(tmp_path / "run")["cascade"][0]
    assert (row["input"], row["kept"], row["manifest_kept"]) == (3, 2, 2)
    assert row["rules"][0]["removed"] == 1

    write_table(table, [(ids[0], year, 100, 0.1, 0.1)])
    with pytest.raises(ValueError, match="changed since the run"):
        build_payload(tmp_path / "run")
