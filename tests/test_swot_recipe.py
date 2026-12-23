"""Recipe-path integration tests for saved Curated SWOT catalogues."""

import json
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq
import pytest

from soba_reference_repo.benchmark.create_test import main as cli_main
from soba_reference_repo.benchmark import swot as swot_test
from test_swot_test import source_row
from report_checks import assert_report_layout


def source_file(folder, mission, **changes):
    path = folder / (f"{mission}_coaligned_catalogue_WV_20260101_20260131_20260201_"
                     "SV_PODAAC-SWOT-KARIN-L2-WINDWAVE-PID0_0.1.parquet")
    row = source_row(
        sar_safe_slc=f"/archive/{mission}_WV_SLC__1SSV_20260107.SAFE:WV_033",
        sar_safe_ocn=f"/archive/{mission}_WV_OCN__2SSV_20260107.SAFE:WV_033",
        **changes,
    )
    pd.DataFrame([row]).to_parquet(path, index=False)
    return path


def test_report_preserves_conflicting_mission_filter_orders(tmp_path):
    catalogues = {mission: source_file(tmp_path, mission) for mission in ("S1A", "S1C")}
    text = (
        'reference = "swot"\noutput_dir = "output"\n'
        'production_date = "20260930"\nversion = "0.1"\ncompile = false\n'
    )
    for mission, order in (("S1A", ("a", "b")), ("S1C", ("b", "a"))):
        text += f'[[catalogues]]\nmission = "{mission}"\npath = "{catalogues[mission].name}"\n'
        for rule in order:
            text += (
                f'[[catalogues.rules]]\nid = "custom_{rule}"\nname = "Filter {rule.upper()}"\n'
                'clauses = [["sar_lat", "le", 90]]\n'
            )
    recipe = tmp_path / "recipe.toml"
    recipe.write_text(text, encoding="utf-8")
    assert cli_main(["--recipe", str(recipe)]) == 0
    (tex_path,) = (tmp_path / "output/report").glob("*.tex")
    rows = [
        [cell.strip() for cell in line.rstrip("\\").split("&")]
        for line in tex_path.read_text().splitlines()
        if line.startswith(("Filter A &", "Filter B &"))
    ]
    assert rows == [
        ["Filter A", "1 / 0", "--"],
        ["Filter B", "1 / 0", "1 / 0"],
        ["Filter A", "--", "1 / 0"],
    ]


def test_curated_swot_plots_use_density_and_curated_labels(tmp_path, monkeypatch):
    from matplotlib.figure import Figure

    source = source_file(tmp_path, "S1A")
    frame = pd.read_parquet(source).rename(columns={"ref_mean_hs_karin": "swot_waveheight"})
    frame["_curation_mission"] = "S1A"
    original_save = Figure.savefig
    labels = []

    def capture_save(figure, path, *args, **kwargs):
        if str(path).endswith("sar_coverage.png"):
            counts = figure.axes[0].collections[0].get_array()
            assert counts is not None
            assert float(counts.sum()) == len(frame)
            assert "SWOT" in figure.axes[0].get_title()
        if str(path).endswith("swot_waveheight_distribution.png"):
            labels.append(figure.axes[0].get_ylabel())
        return original_save(figure, path, *args, **kwargs)

    monkeypatch.setattr(Figure, "savefig", capture_save)
    swot_test.plot_swot_figures(frame, tmp_path / "figures")
    assert labels == ["Curated rows per mission (%)"]


def test_generator_uses_saved_merge_without_reapplying_default_filters(tmp_path):
    from soba_reference_repo.curation import merge_curated, resolve_rules, write_curated

    paths = {
        mission: source_file(tmp_path, mission, **changes)
        for mission, changes in (("S1A", {}), ("S1C", {"max_rainrate_IMERG": 0.1}))
    }
    curated = {}
    provenance = {}
    for mission, source in paths.items():
        rules = resolve_rules(
            [{"id": "imerg_rain", "clauses": [["max_rainrate_IMERG", "le", 0.1]]}]
            if mission == "S1C"
            else []
        )
        destination = tmp_path / f"{mission}_curated.parquet"
        info = write_curated(source, destination, rules, mission)
        curated[mission] = destination
        provenance[mission] = {
            "path": str(source),
            "curated_path": str(destination),
            "input_rows": info["input_rows"],
            "steps": info["steps"],
        }
    merged = tmp_path / "merged.parquet"
    merge_curated(curated, merged)

    test, target, manifest = swot_test.build_swot_test_from_merged(merged, provenance)
    assert test.sar_safe_slc.str.startswith(("S1A", "S1C")).all()
    assert len(test) == 2
    assert target.primary_key.tolist() == test.primary_key.tolist()
    assert [item["mission"] for item in manifest["sources"]] == ["S1A", "S1C"]


def test_recipe_cli_keeps_separate_curated_files_and_pair_and_reports_real_rules(tmp_path):
    a = source_file(tmp_path, "S1A")
    c = source_file(tmp_path, "S1C", max_rainrate_IMERG=0.1)
    recipe = tmp_path / "recipe.toml"
    recipe.write_text(
        'reference = "swot"\noutput_dir = "output"\nproduction_date = "20260930"\n'
        'version = "0.1"\ncompile = false\n'
        f'[[catalogues]]\nmission = "S1A"\npath = "{a.name}"\n'
        f'[[catalogues]]\nmission = "S1C"\npath = "{c.name}"\n'
        '[[catalogues.rules]]\nid = "imerg_rain"\n'
        'clauses = [["max_rainrate_IMERG", "le", 0.1]]\n',
        encoding="utf-8",
    )
    assert cli_main(["--recipe", str(recipe)]) == 0
    root = tmp_path / "output"
    # Curated file dates are the first/last SAR dates kept (all rows on 2026-01-07).
    assert (
        root / "curated/S1A" / ("S1A_curated_WV_20260107_20260107_20260930_"
         "SV_PODAAC-SWOT-KARIN-L2-WINDWAVE-PID0_0.1.parquet")
    ).is_file()
    assert (
        root / "curated/S1C" / ("S1C_curated_WV_20260107_20260107_20260930_"
         "SV_PODAAC-SWOT-KARIN-L2-WINDWAVE-PID0_0.1.parquet")
    ).is_file()
    assert not (root / "merged").exists()
    (test_path,) = list((root / "datasets").rglob("S1_reference_test_dataset_*.parquet"))
    (target_path,) = list((root / "datasets").rglob("S1_target_dataset_*.parquet"))
    assert swot_test.validate_swot_test_pair(test_path, target_path)
    manifest = json.loads((root / "manifest.json").read_text())
    assert manifest["accepted_rows"] == 2
    assert "curated_merge" not in manifest
    assert len(manifest["sources"][0]["quality_filter_steps"]) == 13
    assert len(manifest["sources"][1]["quality_filter_steps"]) == 13
    assert manifest["sources"][0]["path"] == str(a)
    assert manifest["sources"][0]["curated_path"].endswith(
        ("S1A_curated_WV_20260107_20260107_20260930_"
         "SV_PODAAC-SWOT-KARIN-L2-WINDWAVE-PID0_0.1.parquet")
    )
    (tex_path,) = list((root / "report").glob("*.tex"))
    assert tex_path.name == "S1_curated_WV_SWOT_PODAAC_D0.tex"
    tex = tex_path.read_text()
    assert "Catalogue Columns" in tex
    assert "Selection of Tiles / Filtered Co-locations" in tex
    assert "TEST" not in tex and "TARGET" not in tex
    assert "S1 WV SWOT" not in tex
    assert str(recipe) not in tex
    assert str(a) not in tex
    assert str(tmp_path) not in tex
    curated_name = Path(manifest["sources"][0]["curated_path"]).name
    assert r"\path|" + curated_name + "|" in tex
    assert "IMERG" in tex
    assert r"ref\_mean\_hs\_karin" in tex
    assert "Time difference SAR - SWOT (seconds)" in tex
    assert "Maximum rain rate from IMERG (mm/h)" in tex
    assert tex.count(r"\begin{longtable}") <= 1
    assert_report_layout(manifest)


def test_recipe_accepts_swh_reference_date_gt_and_date_lt_and_additive_columns(tmp_path):
    sources = {mission: source_file(tmp_path, mission) for mission in ("S1A", "S1C", "S1D")}
    frame = pd.read_parquet(sources["S1D"])
    frame["swh_swot_l3_20km"] = 2.1
    frame["polarization"] = "VV"
    frame.to_parquet(sources["S1D"], index=False)

    recipe = tmp_path / "recipe.toml"
    recipe.write_text(
        'reference = "swot"\nreference_variable = "swh"\n'
        'output_dir = "output"\nproduction_date = "20260930"\n'
        'version = "1.0"\ncompile = false\n'
        f'[[catalogues]]\nmission = "S1A"\npath = "{sources["S1A"].name}"\n'
        '[[catalogues.rules]]\nid = "sar_start"\nname = "S1A after cutoff"\n'
        'clauses = [["sar_time", "date_gt", "2024-11-25"], '
        '["sar_time", "date_lt", "2027-01-01"]]\n'
        f'[[catalogues]]\nmission = "S1C"\npath = "{sources["S1C"].name}"\n'
        f'[[catalogues]]\nmission = "S1D"\npath = "{sources["S1D"].name}"\n'
        '[[catalogues.rules]]\nid = "sar_start"\nname = "S1D after cutoff"\n'
        'clauses = [["sar_time", "date_gt", "2025-06-03"]]\n',
        encoding="utf-8",
    )

    assert cli_main(["--recipe", str(recipe)]) == 0
    root = tmp_path / "output"
    assert not (root / "merged").exists()
    manifest = json.loads((root / "manifest.json").read_text())
    d_source = next(item for item in manifest["sources"] if item["mission"] == "S1D")
    assert d_source["curated_rows"] == 1
    d_curated = pq.read_table(d_source["curated_path"])
    assert "polarization" in d_curated.column_names
    sar_start = next(rule for rule in d_source["quality_filter_steps"] if rule["id"] == "sar_start")
    assert sar_start["remaining"] == 1


def test_recipe_common_filters_are_not_repeated_by_mission(tmp_path):
    a = source_file(tmp_path, "S1A")
    c = source_file(tmp_path, "S1C")
    recipe = tmp_path / "recipe.toml"
    recipe.write_text(
        'reference = "swot"\noutput_dir = "output"\nproduction_date = "20260930"\n'
        'version = "0.1"\ncompile = false\n'
        f'[[catalogues]]\nmission = "S1A"\npath = "{a.name}"\n'
        f'[[catalogues]]\nmission = "S1C"\npath = "{c.name}"\n',
        encoding="utf-8",
    )
    assert cli_main(["--recipe", str(recipe)]) == 0
    (tex_path,) = list((tmp_path / "output/report").rglob("*.tex"))
    tex = tex_path.read_text()
    assert "Selection of Tiles / Filtered Co-locations" in tex
    assert "TEST" not in tex and "TARGET" not in tex
    assert "complete footprint overlap" in tex


def test_recipe_rejects_unsafe_tex_filename_before_writing(tmp_path):
    source = source_file(tmp_path, "S1A")
    unsafe = source.with_name(source.stem + "|evil.parquet")
    source.rename(unsafe)
    recipe = tmp_path / "recipe.toml"
    recipe.write_text(
        f'reference = "swot"\noutput_dir = "output"\nproduction_date = "20260930"\n'
        f'version = "0.1"\n[[catalogues]]\nmission = "S1A"\npath = "{unsafe.name}"\n'
    )
    with pytest.raises(ValueError, match="unsafe"):
        cli_main(["--recipe", str(recipe)])
    assert not (tmp_path / "output").exists()


def test_recipe_rejects_unsafe_source_directory_before_writing(tmp_path):
    unsafe_dir = tmp_path / "un|safe"
    unsafe_dir.mkdir()
    source = source_file(unsafe_dir, "S1A")
    recipe = tmp_path / "recipe.toml"
    recipe.write_text(
        f'reference = "swot"\noutput_dir = "output"\nproduction_date = "20260930"\n'
        'version = "0.1"\n[[catalogues]]\nmission = "S1A"\n'
        f'path = "{source.relative_to(tmp_path)}"\n'
    )
    with pytest.raises(ValueError, match="unsafe"):
        cli_main(["--recipe", str(recipe)])
    assert not (tmp_path / "output").exists()


def test_failed_pair_retains_curated_provenance(tmp_path, monkeypatch):
    source = source_file(tmp_path, "S1A")
    recipe = tmp_path / "recipe.toml"
    recipe.write_text(
        f'reference = "swot"\noutput_dir = "output"\nproduction_date = "20260930"\n'
        f'version = "0.1"\n[[catalogues]]\nmission = "S1A"\npath = "{source.name}"\n'
    )

    def fail_pair(*args):
        raise ValueError("forced pair failure")

    monkeypatch.setattr(swot_test, "build_swot_test_from_merged", fail_pair)
    with pytest.raises(ValueError, match="forced pair failure"):
        cli_main(["--recipe", str(recipe)])
    root = tmp_path / "output"
    manifest = json.loads((root / "manifest.json").read_text())
    assert manifest["status"] == "failed"
    assert manifest["sources"][0]["path"] == str(source)
    assert manifest["sources"][0]["curated_rows"] == 1
    assert manifest["sources"][0]["steps"][-1]["id"] == "accepted_classes"
    assert "curated_merge" not in manifest
    assert not (root / "merged").exists()


def test_report_does_not_claim_disabled_overlap_or_time_threshold(tmp_path):
    source = source_file(tmp_path, "S1A", overlap_pct=80, ref_time_delta=8000)
    recipe = tmp_path / "recipe.toml"
    recipe.write_text(
        f'reference = "swot"\noutput_dir = "output"\nproduction_date = "20260930"\n'
        f'version = "0.1"\n[[catalogues]]\nmission = "S1A"\npath = "{source.name}"\n'
        '[[catalogues.rules]]\nid = "full_overlap"\nenabled = false\n'
        '[[catalogues.rules]]\nid = "time_under_two_hours"\nenabled = false\n'
    )
    assert cli_main(["--recipe", str(recipe)]) == 0
    (tex_path,) = list((tmp_path / "output/report").rglob("*.tex"))
    tex = tex_path.read_text()
    assert "full footprint overlap" not in tex
    assert "no additional distance cutoff" not in tex
    assert "time co-location criterion" not in tex.lower()
    assert "complete footprint overlap" not in tex
    assert "observations separated by less than two hours" not in tex


def test_recipe_key_matches_exported_float32_coordinates_at_rounding_boundary(tmp_path):
    source = source_file(tmp_path, "S1A", ref_lon=1.05)
    recipe = tmp_path / "recipe.toml"
    recipe.write_text(
        f'reference = "swot"\noutput_dir = "output"\nproduction_date = "20260930"\n'
        f'version = "0.1"\n[[catalogues]]\nmission = "S1A"\npath = "{source.name}"\n'
    )
    assert cli_main(["--recipe", str(recipe)]) == 0
    (test_path,) = list((tmp_path / "output/datasets").rglob("S1_reference_test_dataset_*.parquet"))
    (target_path,) = list((tmp_path / "output/datasets").rglob("S1_target_dataset_*.parquet"))
    assert swot_test.validate_swot_test_pair(test_path, target_path)


def test_recipe_rejects_safe_from_another_mission(tmp_path):
    path = tmp_path / ("S1C_coaligned_catalogue_WV_20260101_20260131_20260201_"
                       "SV_PODAAC-SWOT-KARIN-L2-WINDWAVE-PID0_0.1.parquet")
    pd.DataFrame([source_row()]).to_parquet(path, index=False)
    recipe = tmp_path / "recipe.toml"
    recipe.write_text(
        f'reference = "swot"\noutput_dir = "output"\nproduction_date = "20260930"\n'
        f'version = "0.1"\n[[catalogues]]\nmission = "S1C"\npath = "{path.name}"\n'
    )
    with pytest.raises(ValueError, match="SAFE mission mismatch"):
        cli_main(["--recipe", str(recipe)])
    manifest = json.loads((tmp_path / "output/manifest.json").read_text())
    assert manifest["status"] == "failed"


def test_recipe_excludes_missing_safe_placeholder_without_mission_error(tmp_path):
    source = source_file(tmp_path, "S1A")
    frame = pd.read_parquet(source)
    missing = frame.iloc[0].copy()
    missing["sar_safe_slc"] = "nan"
    pd.concat([frame, pd.DataFrame([missing])], ignore_index=True).to_parquet(source, index=False)
    recipe = tmp_path / "recipe.toml"
    recipe.write_text(
        f'reference = "swot"\noutput_dir = "output"\nproduction_date = "20260930"\n'
        f'version = "0.1"\n[[catalogues]]\nmission = "S1A"\npath = "{source.name}"\n'
    )
    assert cli_main(["--recipe", str(recipe)]) == 0
    manifest = json.loads((tmp_path / "output/manifest.json").read_text())
    assert manifest["excluded_rows"]["missing_key_fields"] == 1


def test_recipe_rejects_unimplemented_reference_before_writing(tmp_path):
    recipe = tmp_path / "recipe.toml"
    recipe.write_text(
        'reference = "alti"\noutput_dir = "output"\n'
        'production_date = "20260930"\nversion = "0.1"\n'
        '[[catalogues]]\nmission = "S1A"\npath = "missing.parquet"\n'
    )
    with pytest.raises(ValueError, match="unsupported reference.*alti"):
        cli_main(["--recipe", str(recipe)])
    assert not (tmp_path / "output").exists()


def test_recipe_refuses_existing_output_directory(tmp_path):
    source = source_file(tmp_path, "S1A")
    output = tmp_path / "output"
    output.mkdir()
    (output / "keep.txt").write_text("untouched")
    recipe = tmp_path / "recipe.toml"
    recipe.write_text(
        f'reference = "swot"\noutput_dir = "output"\nproduction_date = "20260930"\n'
        f'version = "0.1"\n[[catalogues]]\nmission = "S1A"\npath = "{source.name}"\n'
    )
    with pytest.raises(FileExistsError):
        cli_main(["--recipe", str(recipe)])
    assert sorted(p.name for p in output.iterdir()) == ["keep.txt"]


def test_run_swot_recipe_applies_quality_disclaimer(tmp_path):
    flagged_slc = "S1A_WV_SLC_FLAGGED.SAFE"
    clean_slc = "S1A_WV_SLC_CLEAN.SAFE"
    source = tmp_path / "S1A_coaligned_catalogue_WV_20260101_20260131_20260201_" \
        "SV_PODAAC-SWOT-KARIN-L2-WINDWAVE-PID0_0.1.parquet"
    rows = [
        source_row(sar_safe_slc=f"/archive/{flagged_slc}:WV_001",
                   sar_safe_ocn="/archive/S1A_WV_OCN__2SSV_20260107.SAFE:WV_001"),
        source_row(sar_safe_slc=f"/archive/{clean_slc}:WV_001",
                   sar_safe_ocn="/archive/S1A_WV_OCN__2SSV_20260108.SAFE:WV_001"),
    ]
    pd.DataFrame(rows).to_parquet(source, index=False)

    qd_dir = tmp_path / "qd"
    qd_dir.mkdir()
    pd.DataFrame({"product_name": [flagged_slc]}).to_parquet(
        qd_dir / "impacted_products.parquet", index=False)

    recipe = tmp_path / "recipe.toml"
    recipe.write_text(
        'reference = "swot"\noutput_dir = "output"\n'
        'production_date = "20260930"\nversion = "0.2"\ncompile = false\n'
        'quality_disclaimers = "qd"\n'
        f'[[catalogues]]\nmission = "S1A"\npath = "{source.name}"\n'
        '[[catalogues.rules]]\nid = "quality_disclaimer_filter"\n'
        'name = "not in the quality-disclaimer list"\n'
        'clauses = [["quality_disclaimer_filter", "qd_flagged", '
        '["sar_safe_slc", "sar_safe_ocn"]]]\n',
        encoding="utf-8",
    )
    assert cli_main(["--recipe", str(recipe)]) == 0

    (curated,) = (tmp_path / "output/curated/S1A").glob("*.parquet")
    safes = pq.read_table(curated, columns=["sar_safe_slc"]).column(
        "sar_safe_slc").to_pylist()
    assert len(safes) == 1
    assert clean_slc in safes[0]
    assert flagged_slc not in safes[0]


def test_run_swot_recipe_records_recipe_attribute(tmp_path):
    source = source_file(tmp_path, "S1A")
    recipe = tmp_path / "recipe.toml"
    recipe.write_text(
        'reference = "swot"\noutput_dir = "output"\n'
        'production_date = "20260930"\nversion = "0.1"\ncompile = false\n'
        f'[[catalogues]]\nmission = "S1A"\npath = "{source.name}"\n',
        encoding="utf-8",
    )
    assert cli_main(["--recipe", str(recipe)]) == 0

    (curated,) = (tmp_path / "output/curated/S1A").glob("*.parquet")
    meta = pq.read_schema(curated).metadata or {}
    assert meta[b"recipe_path"] == str(Path(recipe).resolve()).encode()
    assert meta[b"dataset_version"] == b"0.1"
    assert meta[b"production_date"] == b"20260930"


def test_run_swot_recipe_names_curated_file_after_kept_sar_dates(tmp_path):
    source = tmp_path / ("S1A_coaligned_catalogue_WV_20260101_20260131_20260201_"
                         "SV_PODAAC-SWOT-KARIN-L2-WINDWAVE-PID0_0.1.parquet")
    rows = [
        source_row(sar_time=pd.Timestamp(day, tz="UTC"),
                   sar_safe_slc=f"/archive/S1A_WV_SLC__1SSV_{tag}.SAFE:WV_001",
                   sar_safe_ocn=f"/archive/S1A_WV_OCN__2SSV_{tag}.SAFE:WV_001")
        for day, tag in (("2026-01-03 10:00", "A"), ("2026-01-12 10:00", "B"),
                         ("2026-01-20 10:00", "C"))
    ]
    pd.DataFrame(rows).to_parquet(source, index=False)
    recipe = tmp_path / "recipe.toml"
    recipe.write_text(
        'reference = "swot"\noutput_dir = "output"\n'
        'production_date = "20260930"\nversion = "0.1"\ncompile = false\n'
        f'[[catalogues]]\nmission = "S1A"\npath = "{source.name}"\n'
        '[[catalogues.rules]]\nid = "sar_start"\nname = "after 2026-01-10"\n'
        'clauses = [["sar_time", "date_gt", "2026-01-10"]]\n',
        encoding="utf-8",
    )
    assert cli_main(["--recipe", str(recipe)]) == 0

    (curated,) = (tmp_path / "output/curated/S1A").glob("*.parquet")
    assert curated.name == ("S1A_curated_WV_20260112_20260120_20260930_"
                            "SV_PODAAC-SWOT-KARIN-L2-WINDWAVE-PID0_0.1.parquet")
