"""coalign: the wave buoy reference (soba_matchups ``buoy_waves``, CERSAT/SIAM daily files)."""

import pyarrow.parquet as pq
from coalign_fixtures import make_archive, make_item, point, write_day

from soba_reference_repo.coalign.catalogue import build_catalogues
from soba_reference_repo.coalign.products import product_name, reference_for
from soba_reference_repo.coalign.wv import columns, item_rows, slc_safe_dir
from soba_reference_repo.validation.catalogue import validate_dataset

PRODUCT = "INSITU_CMEMS_WAVE_CERSAT"
NAME = "INSITU_CMEMS_WAVE_CERSAT"


def buoy_point(lon, lat, **fields):
    """A STAC point of the buoy reference, as soba_matchups writes it."""
    base = {
        "platform_id": "41044", "swh": 2.5, "swh_rejection_flag": 0, "vhm0": 2.4, "vhm0_qc": 1,
        "position_qc": 1, "time_qc": 1, "sensor_level": 0, "data_mode": "nrt",
    }
    base.update(fields)
    return point(lon, lat, **base)


def buoy_item(ocn_dir, imagette=1, points=None, **kwargs):
    item = make_item(ocn_dir, imagette, points or [buoy_point(-72.33, -66.2)],
                     source="CMEMS in situ wave", version="CERSAT/SIAM daily files, nrt", **kwargs)
    matchup = item["properties"]["sarmatchup:matchups"][0]
    matchup["reference_file"] = "cmems_wave_20261119000000.parquet"
    return item


def test_the_buoy_product_is_mapped_and_named():
    reference = reference_for(PRODUCT)
    assert product_name(reference, "CERSAT/SIAM daily files, nrt") == NAME
    assert product_name(reference, "CERSAT/SIAM daily files, rep") == NAME  # rep and nrt: one file
    assert reference.flag == "swh_rejection_flag"
    names = [column for column, _ in reference.params]
    assert names[0] == "swh_buoy" and "platform_id_buoy" in names
    assert reference.key_fields == ("ref_time_utc", "platform_id", "sensor_level")
    assert len(columns(names)) == len(set(columns(names)))


def test_a_buoy_row_keeps_every_field_the_curation_needs(tmp_path):
    ocn_dir = make_archive(tmp_path / "arch")
    item = buoy_item(ocn_dir, points=[buoy_point(-72.33, -66.2, swh=None, vhm0=99999.0,
                                                 swh_rejection_flag=56, vhm0_qc=None,
                                                 data_mode="rep")])
    rows, skipped = item_rows(item, reference_for(PRODUCT), slc_safe_dir)
    assert skipped == "" and len(rows) == 1
    row = rows[0]
    assert row["swh_buoy"] is None  # an empty height stays empty: nothing is dropped or invented
    assert row["vhm0_buoy"] == 99999.0  # and a fill value is kept as given
    assert row["ref_flag"] == 56 and isinstance(row["ref_flag"], int)
    assert row["platform_id_buoy"] == "41044" and row["data_mode_buoy"] == "rep"
    assert row["vhm0_qc_buoy"] is None and row["time_qc_buoy"] == 1.0
    assert row["ref_id"] == "cmems_wave_20261119000000.parquet"
    assert row["ref_source"] == "CMEMS in situ wave"
    assert row["_product"] == NAME


def _tree(tmp_path):
    ocn_dir = make_archive(tmp_path / "arch")
    product = tmp_path / "stac" / "buoy" / "wv_cmems-cersat"
    two = [buoy_point(-72.33, -66.2), buoy_point(-72.33, -66.2, platform_id="cw1300131",
                                                 data_mode="rep")]
    write_day(product, "2026-11-19", [buoy_item(ocn_dir, 1, two)], reference_product=PRODUCT,
              layout="ocn/wv")
    return product


def test_a_buoy_catalogue_is_built_with_typed_columns(tmp_path):
    product = _tree(tmp_path)
    paths, counts = build_catalogues([product], "2026-11-19", "2026-11-19", tmp_path / "out",
                                     production="20261126", slc_lookup=slc_safe_dir)
    assert counts["rows"] == 2 and counts["items"] == 1
    assert [p.name for p in paths] == [
        f"S1C_coaligned_catalogue_WV_20261119_20261119_20261126_SV_{NAME}_0.1.parquet"]
    table = pq.read_table(paths[0])
    assert table["platform_id_buoy"].to_pylist() == ["41044", "cw1300131"]
    assert table["data_mode_buoy"].to_pylist() == ["nrt", "rep"]
    assert str(table.schema.field("platform_id_buoy").type) == "string"
    assert str(table.schema.field("swh_buoy").type) == "double"
    assert str(table.schema.field("ref_flag").type) == "int64"
    meta = {k.decode(): v.decode() for k, v in table.schema.metadata.items()}
    assert meta["source buoy"] == "CMEMS in situ wave"
    assert "source alti" not in meta  # the name starts like CMEMS-WAV, the kind must not
    report = validate_dataset(paths[0], "catalogue")
    failed = [c for c in report.checks if c[0] == "FAIL"]
    assert not failed, failed
    assert ("PASS", "Reference product in the spec list") in [(c[0], c[1]) for c in report.checks]


def test_the_key_tells_apart_the_records_of_one_buoy_in_one_imagette(tmp_path):
    ocn_dir = make_archive(tmp_path / "arch")
    first = buoy_point(-72.33, -66.2, ref_time_utc="2026-11-19T00:10:00.000000000Z")
    later = buoy_point(-72.33, -66.2, ref_time_utc="2026-11-19T00:20:00.000000000Z")
    other_level = buoy_point(-72.33, -66.2, ref_time_utc="2026-11-19T00:10:00.000000000Z",
                             sensor_level=1)
    other_buoy = buoy_point(-72.33, -66.2, ref_time_utc="2026-11-19T00:10:00.000000000Z",
                            platform_id="cw1300131")
    product = tmp_path / "stac" / "buoy" / "wv_cmems-cersat"
    write_day(product, "2026-11-19",
              [buoy_item(ocn_dir, 1, [first, later, other_level, other_buoy])],
              reference_product=PRODUCT, layout="ocn/wv")
    paths, counts = build_catalogues([product], "2026-11-19", "2026-11-19", tmp_path / "out",
                                     production="20261126", slc_lookup=slc_safe_dir)
    assert counts["rows"] == 4 and "dropped_duplicate_key" not in counts  # nothing is dropped
    keys = pq.read_table(paths[0])["primary_key"].to_pylist()
    assert len(set(keys)) == 4
    assert keys[0].endswith(":WV_001_20261119T001000_41044_0_-72.3300_-66.2000")


def test_the_other_references_keep_the_spec_key(tmp_path):
    ocn_dir = make_archive(tmp_path / "arch")
    item = make_item(ocn_dir, 1, [point(-72.33, -66.2, wind_speed=1.0)])
    rows, _ = item_rows(item, reference_for("KNMI_HSCAT_HY2B_25KM"), slc_safe_dir)
    assert rows[0]["primary_key"].endswith(":WV_001_-72.3300_-66.2000")


def test_the_source_kind_of_a_product_name():
    from soba_reference_repo.coalign.catalogue import reference_kind

    assert reference_kind("INSITU_CMEMS_WAVE_CERSAT") == "buoy"
    assert reference_kind("CMEMS-WAV-L3-ALTI-TAC") == "alti"
    assert reference_kind("KNMI-HSCAT-HY2-25km") == "scat"
    assert reference_kind("PODAAC-SWOT-KARIN-L2-WINDWAVE-D0") == "swot"
    assert reference_kind("C3S-WAVE-L2P-INTERIM") == "alti"
