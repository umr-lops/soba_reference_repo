"""IW x SWOT catalogue report from a small synthetic catalogue (no LaTeX compilation)."""

import json

import pytest

from soba_reference_repo import iw_catalogue_report as report
from soba_reference_repo.coalign import iw
from soba_reference_repo.coalign.catalogue import build_catalogues

from test_coalign_iw import GRD, GRD_HH, item, point, write_day


@pytest.fixture
def catalogues(tmp_path):
    collection = tmp_path / "swot" / "d2"
    write_day(collection, "2026-11-22", [
        item(GRD, [point(1.0, 2.0), point(3.0, 4.0, sar_incidence_angle=18.0,
                                          sar_angles_coarse=True),
                   point(5.0, 6.0, sar_distance_to_coast=-4.0)]),
        item(GRD_HH, [point(7.0, -76.0)]),
    ])
    paths, _ = build_catalogues([collection], "2026-11-22", "2026-11-22", tmp_path / "out",
                                production="20261202", mode=iw.IW())
    return paths


def test_describe_file_rejects_other_names():
    info = report.describe_file(
        "S1C_coaligned_catalogue_IW_20261117_20261124_20261202_DV_"
        "PODAAC-SWOT-KARIN-L2-WINDWAVE-D2_0.1.parquet")
    assert (info["sat"], info["pol"], info["release"], info["version"]) == \
        ("S1C", "DV", "D2", "0.1")
    with pytest.raises(ValueError):
        report.describe_file("S1A_coaligned_catalogue_WV_x.parquet")


def test_collect_counts_rows_and_flags(catalogues):
    collected = report.collect(catalogues)
    flags = collected["releases"]["D2"]["flags"]
    assert flags["rows"] == 4
    assert flags["angles_coarse"] == 1
    assert flags["incidence_out_of_band"] == 1
    assert flags["land"] == 1
    assert collected["releases"]["D2"]["map"].sum() == 4
    assert sum(collected["releases"]["D2"]["monthly"]["S1C"].values()) == 4
    columns = {name: fill for name, _, fill, _ in report.column_table(collected)}
    assert columns["primary_key"] == 100.0
    assert columns["sar_path_grd"] == 0.0  # no archive configured


def test_build_report_without_pdf(catalogues, tmp_path):
    out = tmp_path / "report"
    result = report.build_report(catalogues, out, version="0.1", production_date="20261202",
                                 compile_report=False)
    assert result["pdf"] is None
    tex = result["tex"].read_text()
    assert r"\begin{document}" in tex and r"S1C\_\allowbreak{}coaligned" in tex
    page = result["html"].read_text()
    assert "Sentinel-1 IW &times; SWOT KaRIn" in page and "data:image/png;base64" in page
    assert {p.name for p in result["figures"].values()} == \
        {"map_D2.png", "monthly_D2.png", "hist_D2.png"}
    summary = json.loads((out / "iw_catalogue_report.json").read_text())
    assert summary["releases"]["D2"]["flags"]["rows"] == 4
