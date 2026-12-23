"""New version of TEST Parquets with ``ref_*`` columns, named after the reference (spec 1.9.0).

The WV TEST datasets 0.1 name their reference columns ``ref_*`` and their SAFE columns
``sar-safe-*``. This command writes the same rows, values and order with the names of the spec:
``alti_*`` / ``swot_*`` / ``scat_*``, ``sar_safe_*`` and ``ref_product``.

Usage:
    soba_rename_test_references --test-dir <dir> --out-dir <new dir> --version X.Y
        --production-date YYYYMMDD
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from soba_reference_repo import spec
from soba_reference_repo.version import library_version
from soba_reference_repo.benchmark.product_format import (
    NAME_RE, VARIABLES, reference_kind, validate_product, write_report,
)

COMMON = {"sar-safe-slc": "sar_safe_slc", "sar-safe-ocn": "sar_safe_ocn",
          "reference_family": "ref_product"}
# ref column -> <name> of <ref>_<name>; the reference parameter is added per variable
REFERENCE = {"ref_lon": "lon", "ref_lat": "lat", "ref_time": "time", "ref_source": "source",
             "ref_product_id": "id", "ref_distance_to_coast_gsfc": "distance_to_coast"}
PARAMETER = {"swh": "ref_swh", "wind-speed": "ref_wind_speed",
             "wind-direction": "ref_wind_direction"}


def rename_table(table: pa.Table, variable: str) -> pa.Table:
    """The same rows with the reference values moved to the columns of their reference."""
    param = VARIABLES[variable][0]
    names = {**REFERENCE, PARAMETER[variable]: param}
    needed = {"primary_key", "reference_family", *names}
    if missing := needed - set(table.column_names):
        raise ValueError(f"missing columns {sorted(missing)}")
    kinds = pa.array([reference_kind(p) for p in table["reference_family"].to_pylist()])
    present = [kind for kind in VARIABLES[variable][1] if kind in set(kinds.to_pylist())]
    if set(kinds.to_pylist()) - set(present):
        raise ValueError(f"unexpected references {sorted(set(kinds.to_pylist()))}")
    columns = {COMMON.get(name, name): table[name] for name in table.column_names
               if name not in names}
    for kind in present:
        rows = pc.equal(kinds, kind)
        for name, new in names.items():
            column = table[name].combine_chunks()
            columns[f"{kind}_{new}"] = pc.if_else(rows, column, pa.scalar(None, column.type))
    return pa.table(columns)


def _attributes(source: Path, variable: str, kinds, date: str, version: str) -> dict:
    old = {key.decode(): value.decode()
           for key, value in (pq.read_schema(source).metadata or {}).items()
           if key not in (b"pandas", b"ARROW:schema")}
    param, _, units, *_ = VARIABLES[variable]
    old = {key: value for key, value in old.items()
           if not (key.startswith("source ") and value == "[]")}
    if "distance_to_coast" in old:
        distance = json.loads(old["distance_to_coast"])
        distance["column"] = ", ".join(f"{kind}_distance_to_coast" for kind in kinds)
        distance["point"] = "<ref>_lon / <ref>_lat (the reference point)"
        old["distance_to_coast"] = json.dumps(distance)
    return {
        **old,
        "library used to produce the parquet": "soba_reference_repo",
        "library version": library_version(),
        "creation date": date,
        "dataset_version": version,
        "soba_format_specification_version": spec.SPEC_VERSION,
        "soba_field_units": json.dumps({
            "sar_distance_to_coast": "km", **{f"{kind}_{param}": units for kind in kinds},
            **{f"{kind}_distance_to_coast": "km" for kind in kinds}}),
        "source test dataset": source.name,
    }


def rename_file(source, out_dir, version: str, date: str) -> Path:
    """Write the renamed TEST Parquet and its page, and validate it."""
    source, out_dir = Path(source), Path(out_dir)
    match = NAME_RE.fullmatch(source.name)
    if match is None or match.group(1) == "target":
        raise ValueError(f"not a TEST file name: {source.name}")
    mode, variable = match.group(2), match.group(4)
    path = out_dir / f"S1_reference_test_dataset_{mode}_{date}_{variable}_{version}.parquet"
    if NAME_RE.fullmatch(path.name) is None:
        raise ValueError(f"version X.Y and production date YYYYMMDD expected: {path.name}")
    if path.exists():
        raise FileExistsError(path)
    table = rename_table(pq.read_table(source), variable)
    kinds = [k for k in VARIABLES[variable][1] if f"{k}_lon" in table.column_names]
    out_dir.mkdir(parents=True, exist_ok=True)
    pq.write_table(table.replace_schema_metadata(
        _attributes(source, variable, kinds, date, version)), path, compression="zstd")
    for warning in validate_product(path):
        print(f"  [WARN] {warning}")
    write_report(path, out_dir / "report" / f"{path.stem}.html",
                 [{"catalogue": mode, "file": source.name, "input": table.num_rows,
                   "rows": table.num_rows}])
    return path


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--test-dir", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--version", required=True, help="X.Y of the new files")
    parser.add_argument("--production-date", required=True, help="YYYYMMDD")
    args = parser.parse_args(argv)
    sources = sorted(args.test_dir.glob("S1_reference_test_dataset_*.parquet"))
    if not sources:
        raise SystemExit(f"no TEST Parquet in {args.test_dir}")
    for source in sources:
        print(f"TEST:   {rename_file(source, args.out_dir, args.version, args.production_date)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
