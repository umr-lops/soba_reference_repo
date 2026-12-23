"""IW x SWOT catalogue report from a small synthetic catalogue (no LaTeX compilation)."""

import json

import pytest

from soba_reference_repo.reports import grd_catalogue as report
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


@pytest.fixture
def alti_catalogues(tmp_path):
    from test_coalign_iw import CCI_POINT, CMEMS_POINT

    paths = []
    for name, label, fields in (("cci", "ESACCI_SEASTATE_L2P_V5", CCI_POINT),
                                ("cmems", "CMEMS_WAV_L3_ALTI_VAVH", CMEMS_POINT)):
        collection = tmp_path / "alti" / name
        write_day(collection, "2026-11-22", [
            item(GRD, [point(1.0, 2.0, **fields), point(3.0, 4.0, **fields)]),
        ], label=label)
        built, _ = build_catalogues([collection], "2026-11-22", "2026-11-22",
                                    tmp_path / f"out_{name}", production="20261202",
                                    mode=iw.IW())
        paths += built
    return paths


def test_describe_file_altimeters():
    info = report.describe_file(
        "S1A_coaligned_catalogue_IW_20141003_20251231_20261203_DV_CCI-SEA-STATE-ALTI-L2-V5_0.1"
        ".parquet")
    assert (info["family"], info["section"], info["pol"]) == ("alti", "CCI", "DV")
    info = report.describe_file(
        "S1D_coaligned_catalogue_IW_20251121_20261201_20261203_SH_CMEMS-WAV-L3-ALTI-TAC_0.1"
        ".parquet")
    assert (info["family"], info["section"]) == ("alti", "CMEMS")


def test_altimeter_report(alti_catalogues, tmp_path):
    out = tmp_path / "report_alti"
    result = report.build_report(alti_catalogues, out, version="0.1",
                                 production_date="20261203", compile_report=False)
    assert result["tex"].name == "S1_catalogue_IW_ALTI_0.1.tex"
    tex, page = result["tex"].read_text(), result["html"].read_text()
    assert "altimeters (ESA CCI Sea State v5, CMEMS L3)" in tex
    assert r"\section{ESA CCI Sea State v5 L2P (CCI-SEA-STATE-ALTI-L2-V5)}" in tex
    assert "Reference missions" in page and "SWOT release" not in page
    assert {p.name for p in result["figures"].values()} == {
        f"{kind}_{s}.png" for kind in ("map", "monthly", "hist") for s in ("CCI", "CMEMS")}
    summary = json.loads((out / "iw_catalogue_report.json").read_text())
    assert summary["family"] == "alti"
    cci, cmems = summary["releases"]["CCI"], summary["releases"]["CMEMS"]
    assert cci["flags"]["quality_good"] == 2 and cmems["flags"].get("quality_good", 0) == 0
    assert cci["sources"] == {"SWOT KaRIn": 2}  # the synthetic items keep the SWOT source name
    columns = {name: desc for name, _, _, desc in report.column_table(report.collect(
        alti_catalogues))}
    assert columns["swh_alti"].startswith("Altimeter significant wave height")


def test_one_report_takes_one_family(catalogues, alti_catalogues, tmp_path):
    with pytest.raises(ValueError, match="one catalogue family"):
        report.collect([*catalogues, *alti_catalogues])


@pytest.fixture
def scat_catalogues(tmp_path):
    from test_coalign_iw import SCAT_POINT

    paths = []
    for label, folder, flag in (("KNMI_HSCAT_HY2B_25KM", "hscat_hy-2b_25km", 0.0),
                                ("KNMI_ASCAT_METOPC_12P5KM", "ascat_metop-c_12.5km", 64.0)):
        collection = tmp_path / "s1" / "scat" / folder
        write_day(collection, "2026-11-22", [item(GRD, [
            point(1.0, 2.0, **{**SCAT_POINT, "quality_flag": flag}),
            point(3.0, 4.0, **{**SCAT_POINT, "quality_flag": 2048.0, "ice_probability": 0.0})])],
            label=label)
        built, _ = build_catalogues([collection], "2026-11-22", "2026-11-22", tmp_path / "out",
                                    production="20261215", mode=iw.IW())
        paths += built
    return paths


def test_describe_file_scatterometers():
    info = report.describe_file(
        "S1A_coaligned_catalogue_IW_20200630_20261213_20261215_DV_KNMI-ASCAT-METOP-12.5km_0.1"
        ".parquet")
    assert (info["family"], info["section"]) == ("scat", "ASCAT-12.5km")


def test_scatterometer_report(scat_catalogues, tmp_path):
    out = tmp_path / "report_scat"
    result = report.build_report(scat_catalogues, out, version="0.1",
                                 production_date="20261215", compile_report=False)
    assert result["tex"].name == "S1_catalogue_IW_SCAT_0.1.tex"
    tex = result["tex"].read_text()
    assert r"\section{KNMI HSCAT HY-2B/C/D 25 km (KNMI-HSCAT-HY2-25km)}" in tex
    # One dot only in the figure names (LaTeX would take ".5km.png" for the extension).
    assert {p.name for p in result["figures"].values()} == {
        f"{kind}_{s}.png" for kind in ("map", "monthly", "hist")
        for s in ("ASCAT-12p5km", "HSCAT-25km")}
    summary = json.loads((out / "iw_catalogue_report.json").read_text())
    hscat, ascat = summary["releases"]["HSCAT-25km"], summary["releases"]["ASCAT-12.5km"]
    assert hscat["flags"]["quality_good"] == 2 and ascat["flags"]["quality_good"] == 1
    assert hscat["flags"]["scat_ice"] == 1
