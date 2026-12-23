"""IW curation (mode = "IW"): recipe checks, batched curation, run and curated report."""

import json

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from soba_reference_repo import curation
from soba_reference_repo.curation import run as curate_dataset
from soba_reference_repo.reports import grd_catalogue as report
from soba_reference_repo.coalign import iw
from soba_reference_repo.coalign.catalogue import build_catalogues

from test_coalign_iw import CCI_POINT, GRD, item, point, write_day

OCN = GRD.replace("GRDH_1SDV", "OCN__2SDV")
SLC = GRD.replace("GRDH_1SDV", "SLC__1SDV")
# Per row: (coast km, rain mm/h, sea ice, out of band, slc twin, quality level, ref_id)
ROWS = [
    (50.0, 0.0, np.nan, False, True, 3, "ESACCI-SEASTATE-L2P-SWH-Jason-3-20261122T1600-fv01.nc"),
    (50.0, 0.0, 0.0, False, True, 3, "ESACCI-SEASTATE-L2P-SWH-Jason-3-20261122T1600-fv01.nc"),
    (2.0, 0.0, np.nan, False, True, 3, "ESACCI-SEASTATE-L2P-SWH-Jason-3-20261122T1600-fv01.nc"),
    (50.0, 1.5, np.nan, False, True, 3, "ESACCI-SEASTATE-L2P-SWH-Jason-3-20261122T1600-fv01.nc"),
    (50.0, 0.0, 0.4, False, True, 3, "ESACCI-SEASTATE-L2P-SWH-Jason-3-20261122T1600-fv01.nc"),
    (50.0, 0.0, np.nan, True, True, 3, "ESACCI-SEASTATE-L2P-SWH-Jason-3-20261122T1600-fv01.nc"),
    (50.0, 0.0, np.nan, False, False, 3, "ESACCI-SEASTATE-L2P-SWH-Jason-3-20261122T1600-fv01.nc"),
    (50.0, 0.0, np.nan, False, True, 1, "ESACCI-SEASTATE-L2P-SWH-Jason-3-20261122T1600-fv01.nc"),
    (50.0, 0.0, np.nan, False, True, 3, "ESACCI-SEASTATE-L2P-SWH-SARAL-20261122T1600-fv01.nc"),
]
RULES = [
    ("sar_start", [["sar_time", "date_gt", "2026-11-22T12:00:00"]]),
    ("triplet", [["sar_safe_slc", "not_in", [""]], ["sar_safe_ocn", "not_in", [""]]]),
    ("incidence_in_band", [["sar_incidence_out_of_band", "eq", 0]]),
    ("far_from_coast", [["ref_distance_to_coast", "gt", 5]]),
    ("no_rain", [["imerg_rainrate", "eq", 0]]),
    ("no_sea_ice", [["sea_ice_concentration", "eq_or_missing", 0]]),
    ("quality_good", [["ref_flag", "eq", 3]]),
    ("saral", [["ref_id", "not_in_window_for",
                ["ref_time", ["SEASTATE-L2P-SWH-SARAL-"], "2023-08-01", "2100-01-01"]]]),
]


def _catalogue(tmp_path, mission_dir="cci"):
    collection = tmp_path / "alti" / mission_dir
    points = [point(1.0 + i, 2.0, **CCI_POINT) for i in range(len(ROWS))]
    write_day(collection, "2026-11-22", [item(GRD, points)], label="ESACCI_SEASTATE_L2P_V5")
    paths, _ = build_catalogues([collection], "2026-11-22", "2026-11-22", tmp_path / "cat",
                                production="20261203", mode=iw.IW())
    path = paths[0]
    table = pq.read_table(path)
    frame = table.to_pandas()
    coast, rain, ice, oob, slc, flag, ref_id = map(list, zip(*ROWS))
    frame["ref_distance_to_coast"] = coast
    frame["imerg_rainrate"] = rain
    frame["sea_ice_concentration"] = ice
    frame["sar_incidence_out_of_band"] = oob
    frame["sar_safe_slc"] = [SLC if has else None for has in slc]
    frame["sar_safe_ocn"] = OCN
    frame["ref_flag"] = flag
    frame["ref_id"] = ref_id
    schema = table.schema
    for name in ("imerg_rainrate", "sea_ice_concentration"):  # no ancillary source configured
        if name not in schema.names:
            schema = schema.append(pa.field(name, pa.float64()))
    pq.write_table(pa.Table.from_pandas(frame, schema=schema, preserve_index=False), path)
    return path


def _recipe(tmp_path, path, report_flag=False):
    lines = ['mode = "IW"', 'reference = "altimeter"', 'output_dir = "run"',
             'production_date = "20261204"', 'version = "1.0"',
             f"report = {str(report_flag).lower()}", "",
             "[[catalogues]]", 'mission = "S1C"', f'path = "{path}"']
    for identifier, clauses in RULES:
        lines += ["[[catalogues.rules]]", f'id = "{identifier}"', f'name = "{identifier}"',
                  f"clauses = {json.dumps(clauses)}"]
    recipe = tmp_path / "recipe.toml"
    recipe.write_text("\n".join(lines) + "\n")
    return recipe


def test_iw_recipe_takes_iw_names_and_repeated_missions(tmp_path):
    path = _catalogue(tmp_path)
    twin = path.with_name(path.name.replace("_DV_", "_DH_"))
    twin.write_bytes(path.read_bytes())
    recipe = _recipe(tmp_path, path)
    recipe.write_text(recipe.read_text() + f'[[catalogues]]\nmission = "S1C"\npath = "{twin}"\n')
    read = curation.read_recipe(recipe)
    assert read["mode"] == "IW" and len(read["catalogues"]) == 2
    recipe.write_text(recipe.read_text().replace('mode = "IW"', 'mode = "EW"'))
    with pytest.raises(ValueError, match="unsupported mode"):
        curation.read_recipe(recipe)


def test_wv_recipe_refuses_iw_catalogue(tmp_path):
    path = _catalogue(tmp_path)
    recipe = _recipe(tmp_path, path)
    recipe.write_text(recipe.read_text().replace('mode = "IW"\n', ""))
    with pytest.raises(ValueError, match="mission/filename conflict"):
        curation.read_recipe(recipe)


def test_curated_filename_keeps_iw_mode():
    name = curation.curated_filename(
        "S1A_coaligned_catalogue_IW_20141006_20251231_20261203_DV_CCI-SEA-STATE-ALTI-L2-V5_0.1"
        ".parquet", "20261204", "1.0", override_dates=("20200630", "20251231"))
    assert name == ("S1A_curated_IW_20200630_20251231_20261204_DV_CCI-SEA-STATE-ALTI-L2-V5_1.0"
                    ".parquet")


def test_date_with_time_and_eq_or_missing_clauses():
    frame = pd.DataFrame({
        "sar_time": pd.to_datetime(["2020-06-30T11:59:59", "2020-06-30T12:00:01"]),
        "sea_ice_concentration": [np.nan, 0.2],
    })
    mask = curation.clause_mask(frame, ["sar_time", "date_gt", "2020-06-30T12:00:00"])
    assert mask.tolist() == [False, True]
    mask = curation.clause_mask(frame, ["sea_ice_concentration", "eq_or_missing", 0])
    assert mask.tolist() == [True, False]
    for bad in ("2020-06-30 12:00", "2020-06-30T25:00:00"):
        with pytest.raises(ValueError):
            curation.clause_mask(frame, ["sar_time", "date_gt", bad])


def test_batched_curation_matches_whole_table(tmp_path):
    path = _catalogue(tmp_path)
    rules = curation.resolve_rules(
        [{"id": i, "name": i, "clauses": c} for i, c in RULES], include_defaults=False)
    whole = curation.write_curated(path, tmp_path / "whole.parquet", rules, "S1C")
    batched = curation.write_curated_batched(path, tmp_path / "batched.parquet", rules, "S1C",
                                             batch_rows=2)
    assert whole["curated_rows"] == batched["curated_rows"] == 2  # sea ice NaN and 0
    assert [(s["id"], s["removed"]) for s in whole["steps"]] == \
        [(s["id"], s["removed"]) for s in batched["steps"]]
    a, b = pq.read_table(tmp_path / "whole.parquet"), pq.read_table(tmp_path / "batched.parquet")
    assert a.to_pylist() == b.to_pylist()
    assert b.column("_curation_row").to_pylist() == [0, 1]
    assert b"rows" not in b.schema.metadata and b"source_catalogue_dataset" in b.schema.metadata


def test_iw_run_writes_curated_file_manifest_and_report(tmp_path):
    path = _catalogue(tmp_path)
    curate_dataset.run_curate_recipe(_recipe(tmp_path, path, report_flag=True),
                                     compile_report=False)
    run = tmp_path / "run"
    manifest = json.loads((run / "manifest.json").read_text())
    assert (manifest["mode"], manifest["status"], manifest["curated_rows"]) == ("IW", "complete", 2)
    removed = {s["id"]: s["removed"] for s in manifest["sources"][0]["steps"]}
    assert removed == {"sar_start": 0, "triplet": 1, "incidence_in_band": 1, "far_from_coast": 1,
                       "no_rain": 1, "no_sea_ice": 1, "quality_good": 1, "saral": 1}
    curated = run / "curated" / "S1C" / ("S1C_curated_IW_20261122_20261122_20261204_DV_"
                                         "CCI-SEA-STATE-ALTI-L2-V5_1.0.parquet")
    assert curated.is_file()
    tex = (run / "report" / "S1_curated_IW_ALTI_1.0.tex").read_text()
    assert r"\section{Curation}" in tex and "curated dataset" in tex
    assert "Pre-curation" not in tex and "Incidence angles out of band" not in tex
    page = (run / "report" / "S1_curated_IW_ALTI_1.0.html").read_text()
    assert "rows removed per rule" in page and "no_sea_ice" in page
    summary = json.loads((run / "report" / "iw_curated_report.json").read_text())
    assert summary["kind"] == "curated" and summary["curation"]["inputs"] == {"CCI": 9}
    # The report can be rebuilt from the run directory.
    assert curate_dataset.main(["--run-dir", str(run), "--no-compile"]) == 0


def test_iw_catalogue_with_no_row_left_gives_no_file(tmp_path):
    path = _catalogue(tmp_path)
    recipe = _recipe(tmp_path, path)
    recipe.write_text(recipe.read_text().replace("2026-11-22T12:00:00", "2026-11-23T00:00:00"))
    recipe.write_text(recipe.read_text().replace("report = false", "report = true"))
    curate_dataset.run_curate_recipe(recipe, compile_report=False)  # no file: no report
    manifest = json.loads((tmp_path / "run" / "manifest.json").read_text())
    assert not (tmp_path / "run" / "report").exists()
    source = manifest["sources"][0]
    assert (source["curated_rows"], source["curated_path"]) == (0, None)
    assert not list((tmp_path / "run" / "curated").rglob("*.parquet"))


def test_curation_rules_table_groups_variants_and_sections():
    cat = "S1{}_coaligned_catalogue_IW_20200101_20201231_20261203_DV_{}_0.1.parquet"
    start = {"S1A": "2020-06-30T12:00:00", "S1C": "2025-05-06"}

    def source(mission, product):
        rules = [{"id": "sar_start", "name": "start",
                  "clauses": [["sar_time", "date_gt", start[mission]]]},
                 {"id": "no_rain", "name": "rain", "clauses": [["imerg_rainrate", "eq", 0]]}]
        steps = [{"id": r["id"], "name": r["name"], "status": "applied", "removed": 1}
                 for r in rules]
        return {"mission": mission, "path": cat.format(mission[-1], product), "rules": rules,
                "steps": steps, "input_rows": 10, "curated_rows": 8}

    tables = report.curation_tables({}, {"sources": [
        source("S1A", "CCI-SEA-STATE-ALTI-L2-V5"), source("S1C", "CMEMS-WAV-L3-ALTI-TAC"),
        source("S1A", "CMEMS-WAV-L3-ALTI-TAC")]})
    assert [(i, a) for i, _, _, a in tables["rules"]] == [
        ("sar_start", "CCI S1A; CMEMS S1A"), ("sar_start", "CMEMS S1C"),
        ("no_rain", "CCI S1A; CMEMS S1A, S1C")]
    assert tables["inputs"] == {"CCI": 10, "CMEMS": 20}
    assert tables["cascade"]["CMEMS"][0][2] == 2


def test_report_refuses_catalogues_mixed_with_curated(tmp_path):
    path = _catalogue(tmp_path)
    curate_dataset.run_curate_recipe(_recipe(tmp_path, path), compile_report=False)
    curated = next((tmp_path / "run" / "curated").rglob("*.parquet"))
    with pytest.raises(ValueError, match="catalogues or curated"):
        report.collect([path, curated])


def test_scatterometer_iw_curation_with_ecmwf_consistency(tmp_path):
    from test_coalign_iw import SCAT_POINT

    collection = tmp_path / "s1" / "scat" / "hscat_hy-2b_25km"
    # (scat speed, scat direction "to", ECMWF speed, ECMWF direction "to", flag, ice probability)
    cases = [(8.0, 350.0, 9.5, 10.0, 0, 0.0),    # kept: 1.5 m/s, 20 deg across north
             (8.0, 350.0, 10.5, 10.0, 0, 0.0),   # speed difference 2.5 m/s
             (8.0, 90.0, 8.0, 130.0, 0, 0.0),    # direction difference 40 deg
             (2.0, 90.0, 2.5, 100.0, 2048, 0.0),  # kept: small-wind bit only
             (8.0, 90.0, 8.0, 90.0, 64, 0.0),     # doubtful KNMI bit
             (8.0, 90.0, 8.0, 90.0, 0, 0.3)]      # ice probability
    points = [point(1.0 + i, 2.0, **{**SCAT_POINT, "wind_speed": s, "wind_direction_to": d,
                                     "quality_flag": float(f), "ice_probability": ice})
              for i, (s, d, _, _, f, ice) in enumerate(cases)]
    write_day(collection, "2026-11-22", [item(GRD, points)], label="KNMI_HSCAT_HY2B_25KM")
    path = build_catalogues([collection], "2026-11-22", "2026-11-22", tmp_path / "cat",
                            production="20261215", mode=iw.IW())[0][0]
    table = pq.read_table(path)
    frame = table.to_pandas()
    frame["ECMWF_Wind_Speed"] = [c[2] for c in cases]
    frame["ECMWF_Wind_Direction"] = [c[3] for c in cases]
    pq.write_table(pa.Table.from_pandas(frame, schema=table.schema, preserve_index=False), path)
    rules = [
        ("quality_good", [["ref_flag", "in", [0, 2048]]]),
        ("scat_no_ice", [["ice_probability", "eq", 0]]),
        ("ecmwf_speed", [["ECMWF_Wind_Speed", "abs_diff_le", ["windspeed_scat", 2]]]),
        ("ecmwf_direction", [["ECMWF_Wind_Direction", "angle_diff_le",
                              ["winddirection_scat", 30]]]),
    ]
    lines = ['mode = "IW"', 'reference = "scat"', 'output_dir = "run"',
             'production_date = "20261215"', 'version = "1.0"', "report = false", "",
             "[[catalogues]]", 'mission = "S1C"', f'path = "{path}"']
    for identifier, clauses in rules:
        lines += ["[[catalogues.rules]]", f'id = "{identifier}"', f'name = "{identifier}"',
                  f"clauses = {json.dumps(clauses)}"]
    recipe = tmp_path / "recipe.toml"
    recipe.write_text("\n".join(lines) + "\n")
    assert curate_dataset.run_curate_recipe(recipe) == 0
    curated = sorted((tmp_path / "run").rglob("*_curated_IW_*KNMI-HSCAT-HY2-25km_1.0.parquet"))
    assert len(curated) == 1
    kept = pq.read_table(curated[0]).to_pandas()
    assert sorted(kept["windspeed_scat"]) == [2.0, 8.0]
