"""Documentation of the coalign wave buoy catalogue: the same document as the other references."""

import pyarrow.parquet as pq
from coalign_fixtures import make_archive, make_item, point, write_day

from soba_reference_repo.reports.wv_catalogue import (
    COALIGN_DESCRIPTIONS,
    build_coalign_report,
    coalign_flags_table,
    coalign_stats,
    read_coalign_catalogues,
)
from soba_reference_repo.coalign.catalogue import build_catalogues
from soba_reference_repo.coalign.products import REFERENCES

PRODUCT = "INSITU_CMEMS_WAVE_CERSAT"
DAY = "2026-11-19"


def buoy_point(lon, lat, **fields):
    base = {"platform_id": "41044", "swh": 2.5, "swh_rejection_flag": 0, "vhm0": 2.4, "vhm0_qc": 1,
            "position_qc": None, "time_qc": 1, "sensor_level": 0, "data_mode": "nrt"}
    base.update(fields)
    return point(lon, lat, **base)


def _build(tmp_path):
    ocn_dir = make_archive(tmp_path / "arch")
    product = tmp_path / "stac" / "buoy" / "wv_cmems-cersat"
    points = [
        buoy_point(-72.33, -66.2, ref_time_utc="2026-11-19T00:10:00.000000000Z"),
        buoy_point(-72.33, -66.2, ref_time_utc="2026-11-19T00:20:00.000000000Z", swh=None,
                   vhm0=None, vhm0_qc=None, swh_rejection_flag=56),
        buoy_point(-72.31, -66.19, platform_id="cw1300131", data_mode="rep", swh=3.1,
                   swh_rejection_flag=2),
    ]
    item = make_item(ocn_dir, 1, points, source="CMEMS in situ wave",
                     version="CERSAT/SIAM daily files, nrt")
    item["properties"]["sarmatchup:matchups"][0]["reference_file"] = "cmems_wave_20261119.parquet"
    write_day(product, DAY, [item], reference_product=PRODUCT, layout="ocn/wv")
    files, _ = build_catalogues([product], DAY, DAY, tmp_path / "cat", production="20261126")
    return tmp_path / "cat", files


def test_a_buoy_catalogue_is_a_buoy_document_and_not_an_unknown_kind(tmp_path):
    folder, files = _build(tmp_path)
    (entry,) = read_coalign_catalogues(folder)
    assert entry["kind"] == "BUOY"
    results = build_coalign_report(folder, tmp_path / "out", compile_report=False)
    assert [r["kind"] for r in results] == ["BUOY"] and results[0]["rows"] == 3


def test_the_buoy_document_describes_the_buoy_and_no_other_reference(tmp_path):
    folder, _ = _build(tmp_path)
    build_coalign_report(folder, tmp_path / "out", compile_report=False)
    tex = (tmp_path / "out" / "S1_catalogue_WV_BUOY_0.1.tex").read_text()
    assert "@@" not in tex
    for text in ("swh\\_buoy", "platform\\_id\\_buoy", "data\\_mode\\_buoy", "wave buoy",
                 "INSITU\\_CMEMS\\_WAVE\\_CERSAT catalogue columns",
                 "Buoy Significant Wave-Height Distribution", "Flags and availability",
                 "Contains 3 matches."):
        assert text in tex, text
    for foreign in ("windspeed\\_scat", "swh\\_alti", "swh\\_swot", "SWOT KaRIn", "HSCAT",
                    "altimeter significant"):
        assert foreign not in tex, foreign
    assert (tmp_path / "out" / "images_S1_catalogue_WV_BUOY_0.1" / "distribution_swh_buoy.png"
            ).is_file()


def test_every_buoy_column_has_a_description(tmp_path):
    folder, files = _build(tmp_path)
    names = [column for column, _ in REFERENCES[PRODUCT].params]
    missing = [name for name in names if name not in COALIGN_DESCRIPTIONS]
    assert not missing, missing
    assert "ref_flag" in COALIGN_DESCRIPTIONS
    # the document's field table lists what the files carry
    assert set(names) <= set(pq.read_schema(files[0]).names)


def test_the_flag_table_counts_the_buoy_flag_bits(tmp_path):
    folder, _ = _build(tmp_path)
    stats = coalign_stats(read_coalign_catalogues(folder))
    flags = stats[PRODUCT]["flags"]
    assert flags["rows"] == 3 and flags["ref_flag_set"] == 2  # 56 and 2 are raised, 0 is not
    table = coalign_flags_table(stats)
    assert "reference flag raised" in table and "2 (66.7" in table


def test_the_html_page_is_written_and_names_the_buoy(tmp_path):
    folder, _ = _build(tmp_path)
    build_coalign_report(folder, tmp_path / "out", compile_report=False)
    page = (tmp_path / "out" / "S1_catalogue_WV_BUOY_0.1.html").read_text()
    assert "wave buoy" in page and "swh_buoy" in page and "platform_id_buoy" in page
    assert "HSCAT" not in page and "altimeter" not in page
