"""WV TEST Parquets with ``ref_*`` columns rewritten with the names of their reference."""

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from soba_reference_repo.benchmark import create_target as create_target_dataset
from soba_reference_repo.benchmark import rename_test_references
from soba_reference_repo.validation import benchmark as validator

NAME = "S1_reference_test_dataset_WV_20261119_swh_0.1.parquet"
NEW = "S1_reference_test_dataset_WV_20261223_swh_0.2.parquet"


@pytest.fixture
def old(tmp_path):
    safes = [f"S1A_WV_SLC__1SSV_2025010{i}.SAFE:WV_00{i}" for i in (1, 2)]
    time = pd.to_datetime(["2025-01-01", "2025-01-02"], utc=True)
    table = pa.Table.from_pandas(pd.DataFrame({
        "primary_key": [f"{safe}_1.0_2.0_abc" for safe in safes], "sar_time": time,
        "sar_incidence_angle": 23.0, "sar_elevation_angle": 20.0, "sar_ground_heading": 190.0,
        "sar_distance_to_coast": [None, 5.0], "sar-safe-slc": safes, "sar-safe-ocn": safes,
        "ref_lon": [1.0, 1.5], "ref_lat": 2.0, "ref_time": time, "ref_source": "sensor",
        "ref_product_id": "granule.nc", "ref_distance_to_coast_gsfc": 10.0,
        "reference_family": ["CMEMS-ALTI-L3-VAVH", "PODAAC-SWOT-KARIN-L2-WINDWAVE-D0"],
        "ref_swh": [2.0, 3.0]}), preserve_index=False)
    table = table.replace_schema_metadata({
        "source alti": "[1]", "source swot": "[2]", "source scat": "[]",
        "source ancillary datasets": "x", "library used to produce the parquet": "x",
        "library version": "x", "creation date": "x"})
    path = tmp_path / "old" / NAME
    path.parent.mkdir()
    pq.write_table(table, path)
    return path


def _run(old, out):
    return rename_test_references.main(["--test-dir", str(old.parent), "--out-dir", str(out),
                                        "--version", "0.2", "--production-date", "20261223"])


def test_same_rows_with_the_names_of_the_references(old, tmp_path):
    assert _run(old, tmp_path / "new") == 0
    table = pq.read_table(tmp_path / "new" / NEW)
    assert not [n for n in table.column_names if n.startswith("ref_") and n != "ref_product"]
    assert table["alti_swh"].to_pylist() == [2.0, None]
    assert table["swot_swh"].to_pylist() == [None, 3.0]
    assert table["swot_lon"].to_pylist() == [None, 1.5]
    assert table["alti_distance_to_coast"].to_pylist() == [10.0, None]
    assert table["primary_key"].to_pylist() == pq.read_table(old)["primary_key"].to_pylist()
    assert b"source scat" not in table.schema.metadata
    with pytest.raises(FileExistsError):
        _run(old, tmp_path / "new")


def test_target_and_validation(old, tmp_path, capsys):
    _run(old, tmp_path / "new")
    out = tmp_path / "target"
    create_target_dataset.main(["--test-dir", str(tmp_path / "new"), "--out-dir", str(out)])
    target = out / NEW.replace("reference_test", "target")
    assert pq.read_schema(target).names == [
        "primary_key", "sar_safe_slc", "sar_safe_ocn", "alti_lon", "alti_lat", "alti_time",
        "swot_lon", "swot_lat", "swot_time"]
    for role, path in (("test", tmp_path / "new" / NEW), ("target", target)):
        assert validator.main(["--type", role, "--reference", "mixed", "--file", str(path)]) == 0
    assert "[WARN] 1 missing values in sar_distance_to_coast" in capsys.readouterr().out
