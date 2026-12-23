"""Read-only validation of individual SOBA Parquets.

TEST, TARGET and CHALLENGER product files (SWOT, SCAT, or mixed references: every IW file and
the WV files from 0.2 on, see ``benchmark.product_format``), and coaligned
CATALOGUE / CURATED datasets (any reference, see ``validation.catalogue``).
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from soba_reference_repo.validation.catalogue import DATASET_TYPES, print_report, validate_dataset
from soba_reference_repo.benchmark.product_format import NAME_RE, validate_product
from soba_reference_repo.benchmark.swot import TARGET_COLUMNS, TEST_COLUMNS, validate_swot_file
from soba_reference_repo.benchmark.hscat import output_columns, validate_scat_file

PRODUCT_TYPES = ("test", "target", "challenger")
FILE_TYPES = (*DATASET_TYPES, *PRODUCT_TYPES)


def validate_file(path: Path, file_type: str, reference: str = "swot") -> bool:
    """Validate one supported product file, not its alignment with another file."""
    if reference not in {"swot", "scat"}:
        raise ValueError(f"unsupported reference: {reference}; supported: swot, scat")
    if file_type not in PRODUCT_TYPES:
        raise ValueError(f"unsupported file type: {file_type}")
    if reference == "scat" and file_type not in ("test", "target"):
        raise ValueError("SCAT validation supports TEST and TARGET files only")
    path = Path(path)
    if not path.is_file():
        raise OSError(f"not a readable Parquet file: {path}")
    if reference == "scat":
        return validate_scat_file(path, file_type)
    if file_type in ("test", "target"):
        return validate_swot_file(path, file_type)

    table = pq.read_table(path)
    if table.column_names != ["primary_key", "swh"]:
        raise ValueError("CHALLENGER schema must be primary_key, swh")
    if table.schema.field("primary_key").type != pa.string():
        raise ValueError("CHALLENGER primary_key type must be string")
    prediction = table.schema.field("swh")
    if prediction.type != pa.float64() or not prediction.nullable:
        raise ValueError("CHALLENGER swh must be nullable float64")
    _validate_keys(table.column("primary_key").to_pylist())
    for value in table.column("swh").to_pylist():
        if value is not None and not math.isfinite(value):
            raise ValueError("CHALLENGER non-null swh values must be finite")
    return True


def _validate_keys(keys):
    if any(not isinstance(key, str) or not key.strip() for key in keys):
        raise ValueError("primary_key values must be non-null and nonempty")
    if len(keys) != len(set(keys)):
        raise ValueError("primary_key values must be unique")


def _print_file_report(path: Path, file_type: str, reference="swot") -> None:
    """Summarize checks only after the complete file validation succeeds."""
    parquet = pq.ParquetFile(path)
    print(f"\n{file_type.upper()}: {path}")
    print(f"  Rows: {parquet.metadata.num_rows:,} | Columns: {len(parquet.schema_arrow)}")
    if file_type in ("test", "target"):
        if reference == "scat":
            schema_arrow = parquet.schema_arrow
            wind_direction = "scat_winddirection" in schema_arrow.names
            variable = "winddirection" if wind_direction else "windspeed"
            columns = output_columns(file_type, variable)
            strings = {"primary_key", "sar_safe_slc", "sar_safe_ocn"}
            types = {
                name: "string|large_string" if name in strings
                else "timestamp[ns]" if name.endswith("time") else "float32"
                for name in columns
            }
        else:
            columns = TEST_COLUMNS if file_type == "test" else TARGET_COLUMNS
            strings = {"primary_key", "sar_safe_slc", "sar_safe_ocn", "swot_source"}
            types = {
                name: "string|large_string" if name in strings
                else "timestamp[ns]" if name.endswith("time") else "float32"
                for name in columns
            }
        policy = "exact columns and order"
    else:
        types = {"primary_key": "string", "swh": "float64 (nullable)"}
        policy = "exact columns and order"
    schema = ", ".join(f"{name}: {dtype}" for name, dtype in types.items())
    print(f"  Schema checked: [{schema}] ({policy})")
    checks = ["Parquet readable"]
    if file_type in ("test", "target"):
        checks += [
            "Exact column names and order",
            "Field types (strings, float32 values, nanosecond timestamps)",
            "Required five metadata attributes",
            "Required values non-null",
            "Non-null numeric values finite",
            "Primary keys non-null, nonempty and unique",
        ]
        if reference == "scat" and file_type == "target":
            checks.append("Reference parameter absent from the target; key values preserved")
        elif reference == "scat":
            checks.append("Selected SCAT reference variable is present; key values preserved")
        else:
            checks += [
                "Primary key components non-null and SAFE name nonempty",
                "Primary key composition (SAFE + SWOT coordinates at 0.1 degree)",
            ]
    else:
        checks += [
            "Exact column names and order (primary_key, swh)",
            "Field types (string keys, nullable float64 predictions)",
            "Primary keys non-null, nonempty and unique",
            "Non-null predictions finite",
        ]
    for check in checks:
        print(f"  [PASS] {check}")
    if file_type == "challenger":
        print("  Note: Missing predictions are allowed; prediction coverage is not checked")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--type", choices=FILE_TYPES, dest="file_type", required=True,
                        help="role of the Parquet supplied with --file")
    parser.add_argument("--file", type=Path, required=True, nargs="+",
                        help="Parquet(s) to validate (read-only); several files are "
                             "accepted for --type catalogue/curated and mixed TEST/TARGET")
    parser.add_argument(
        "--reference", default=None, choices=("swot", "scat", "mixed"),
        help="TEST/TARGET contract: mixed (one column set per reference; default for IW files), "
             "swot (default for the others) or scat (TEST/TARGET only)",
    )
    args = parser.parse_args(argv)
    if args.file_type in DATASET_TYPES:
        return _validate_datasets(parser, args.file, args.file_type)
    if args.reference is None:
        iw = all("_dataset_IW_" in path.name for path in args.file)
        args.reference = "mixed" if iw and args.file_type in ("test", "target") else "swot"
    if args.reference == "mixed":
        if args.file_type not in ("test", "target"):
            parser.error("--reference mixed supports --type test and target only")
        return _validate_mixed(parser, args.file, args.file_type)
    if len(args.file) != 1:
        parser.error(f"--type {args.file_type} validates one file at a time")
    args.file = args.file[0]
    try:
        validate_file(args.file, args.file_type, args.reference)
        _print_file_report(args.file, args.file_type, args.reference)
        print("  Note: Cross-file alignment: not checked (single-file mode)")
    except (ValueError, OSError) as error:
        parser.exit(1, f"validation failed: {error}\n")
    print(f"{args.file_type.upper()} validation passed")
    return 0


def _validate_mixed(parser, paths, file_type) -> int:
    """Validate TEST / TARGET files with one column set per reference; exit 1 on a failure."""
    failed = 0
    for path in paths:
        print(f"\n{file_type.upper()}: {path}")
        try:
            match = NAME_RE.fullmatch(path.name)
            if match and (match.group(1) == "target") != (file_type == "target"):
                raise ValueError(f"the file name is not a {file_type.upper()} one")
            for warning in validate_product(path):
                print(f"  [WARN] {warning}")
            print(f"  [PASS] {pq.read_metadata(path).num_rows:,} rows: file name, columns, types, "
                  "missing values, one reference per row, primary keys, global attributes")
        except (ValueError, OSError) as error:
            print(f"  [FAIL] {error}")
            failed += 1
    print(f"\n{len(paths) - failed}/{len(paths)} {file_type.upper()} file(s) passed")
    if failed:
        parser.exit(1, f"validation failed: {failed} file(s)\n")
    return 0


def _validate_datasets(parser, paths, file_type) -> int:
    """Validate catalogue/curated Parquets; exit 1 when any check fails."""
    failed = []
    for path in paths:
        try:
            report = validate_dataset(path, file_type)
        except (ValueError, OSError) as error:
            print(f"\n{file_type.upper()}: {path}\n  [FAIL] {error}")
            failed.append(path)
            continue
        print_report(report)
        if not report.ok:
            failed.append(path)
    print(f"\n{len(paths) - len(failed)}/{len(paths)} {file_type.upper()} file(s) passed")
    if failed:
        parser.exit(1, f"validation failed: {len(failed)} file(s)\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
