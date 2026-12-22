"""IW reference TEST datasets: curated IW datasets restricted to a list of GRD SAFEs.

The recipe gives a CSV of selected GRD SAFEs (one row per SAFE, its ``tasks`` among ``wave`` and
``wind``) and, per TEST variable, the curated IW datasets to read. A row is kept when its
``sar_safe_grd`` is listed for the task of the variable; nothing else is filtered (the curation
rules were applied upstream).

One Parquet per variable, mixing SAR units and reference products (spec, "Test dataset"). The
reference columns are named after the reference: ``scat_*``, ``alti_*``, ``swot_*``. A file that
mixes altimeters and SWOT has both sets, and each row fills the set of its own reference only;
``ref_product`` gives the product. The ``primary_key`` is unique in a file: when two reference
products share one (the same altimeter point in the CCI and CMEMS databases), the row of the
product listed first in the recipe is kept and the others are counted in the manifest.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
import shutil
import tomllib
from datetime import datetime
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.dataset as pds
import pyarrow.parquet as pq

from . import spec
from .coalign.iw import Archives
from .html_report import _TEMPLATE, PLOTLY_JS, aggregate, column_conformity
from .pdf_support import library_version

KIND = "iw-test"
SPEC_URL = "https://soba.ifremer.fr/parquet_format_specification.html"
CURATED_RE = re.compile(
    r"(S1[A-D])_curated_IW_\d{8}_\d{8}_\d{8}_(SV|SH|DV|DH)_(.+)_\d+\.\d+\.parquet")
# variable of the file name: (task of the SAFE list, <param> of the TEST column <ref>_<param>,
# curated column of each reference, units, label, histogram bins of the report)
VARIABLES = {
    "swh": ("wave", "swh", {"alti": "swh_alti", "swot": "swh_swot"}, "m",
            "Reference Hs (m)", (0, 15, 0.1)),
    "wind-speed": ("wind", "windspeed", {"scat": "windspeed_scat"}, "m s-1",
                   "Reference wind speed (m/s)", (0, 30, 0.5)),
    "wind-direction": ("wind", "winddirection", {"scat": "winddirection_scat"},
                       "degrees clockwise from North, direction the wind blows to",
                       "Reference wind direction (deg)", (0, 360, 10)),
}
SAFE_COLUMNS = {"sar_path_ocn": "sar_safe_ocn", "sar_path_slc": "sar_safe_slc",
                "sar_path_grd": "sar_safe_grd"}
# Columns of the row itself, then those of its reference: ``ref_<name>`` while the rows are
# built (as in the curated datasets), ``<ref>_<name>`` in the TEST Parquet.
SAR_COLUMNS = (
    "primary_key", "sar_time", "sar_incidence_angle", "sar_elevation_angle",
    "sar_ground_heading", "sar_orbit_direction", "sar_path_ocn", "sar_path_slc", "sar_path_grd",
    "sar_safe_grd", "sar_safe_slc", "sar_safe_ocn",
)
REF_NAMES = ("lon", "lat", "time", "source", "distance_to_coast", "id", "flag",
             "time_delta_min")
# May be null: SAFEs not on the archive, geometry absent from the sources (both mandatory in the
# spec), and the columns that the spec does not ask for.
NULLABLE = ("sar_path_ocn", "sar_path_slc", "sar_path_grd", "sar_orbit_direction")
REF_NULLABLE = ("geometry", "id", "flag", "time_delta_min")
_RECIPE_KEYS = {"kind", "production_date", "version", "output_dir", "safe_list",
                "safe_list_sha256", "archives", "datasets"}


def reference_columns(variable: str, kind: str) -> dict[str, str]:
    """``ref_<name>`` -> ``<ref>_<name>`` for one reference kind (alti, swot, scat)."""
    names = ("lon", "lat", VARIABLES[variable][1], *REF_NAMES[2:], "geometry")
    return {f"ref_{name}": f"{kind}_{name}" for name in names}


def output_columns(variable: str) -> list[str]:
    """Columns of the TEST Parquet of a variable, in order."""
    blocks = [reference_columns(variable, kind).values() for kind in VARIABLES[variable][2]]
    return [*SAR_COLUMNS, *(name for block in blocks for name in block), "ref_product",
            "source_dataset"]


def reference_kind(product: str) -> str:
    """alti, swot or scat, from the ``<refproductname>`` of a curated dataset."""
    return "swot" if "SWOT" in product else "scat" if product.startswith("KNMI") else "alti"


def sha256(path) -> str:
    """Hex digest of a file."""
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def is_iw_test_recipe(path) -> bool:
    """Whether a TOML recipe is one of this module (``kind = "iw-test"``)."""
    with Path(path).open("rb") as stream:
        return tomllib.load(stream).get("kind") == KIND


def read_recipe(path) -> dict:
    """Load and check a recipe; relative paths resolve against the recipe file."""
    path = Path(path).resolve()
    with path.open("rb") as stream:
        recipe = tomllib.load(stream)
    unknown = set(recipe) - _RECIPE_KEYS
    missing = _RECIPE_KEYS - {"safe_list_sha256", "archives"} - set(recipe)
    if unknown or missing:
        raise ValueError(f"recipe keys: unknown {sorted(unknown)}, missing {sorted(missing)}")
    if recipe["kind"] != KIND:
        raise ValueError(f"kind must be {KIND!r}")
    if not re.fullmatch(r"\d{8}", str(recipe["production_date"])):
        raise ValueError("production_date must use YYYYMMDD")
    datetime.strptime(recipe["production_date"], "%Y%m%d")
    if not re.fullmatch(r"\d+\.\d+", str(recipe["version"])):
        raise ValueError("version must use X.Y")
    recipe["output_dir"] = (path.parent / recipe["output_dir"]).resolve()
    recipe["safe_list"] = (path.parent / recipe["safe_list"]).resolve()
    expected = recipe.get("safe_list_sha256")
    if expected and sha256(recipe["safe_list"]) != expected:
        raise ValueError(f"safe_list_sha256 does not match {recipe['safe_list']}")
    if set(recipe.get("archives", {})) - {"ocn", "l1"}:
        raise ValueError("archives accepts ocn and l1 only")
    seen = set()
    for item in recipe["datasets"]:
        if set(item) != {"variable", "inputs"} or not item["inputs"]:
            raise ValueError("a dataset has a variable and nonempty inputs")
        if item["variable"] not in VARIABLES or item["variable"] in seen:
            raise ValueError(f"unsupported or repeated variable: {item['variable']!r}")
        seen.add(item["variable"])
        item["inputs"] = [(path.parent / name).resolve() for name in item["inputs"]]
        if len(set(item["inputs"])) != len(item["inputs"]):
            raise ValueError(f"{item['variable']}: repeated input")
        for source in item["inputs"]:
            match = CURATED_RE.fullmatch(source.name)
            if match is None or not spec.is_spec_product(match.group(3)):
                raise ValueError(f"not a curated IW dataset: {source.name}")
            if not source.is_file():
                raise FileNotFoundError(source)
    if not seen:
        raise ValueError("datasets must be nonempty")
    return recipe


def read_safe_list(path) -> dict[str, list[str]]:
    """GRD SAFE names per task, from the ``sar_safe_grd`` and ``tasks`` columns of the CSV."""
    table = pd.read_csv(path, usecols=["sar_safe_grd", "tasks"], dtype=str)
    if table.isna().any().any() or table["sar_safe_grd"].duplicated().any():
        raise ValueError(f"{path}: empty value or repeated SAFE")
    tasks = table["tasks"].str.split(",").map(lambda names: {name.strip() for name in names})
    unknown = set().union(*tasks) - {"wave", "wind"}
    if unknown:
        raise ValueError(f"{path}: unknown tasks {sorted(unknown)}")
    return {task: table["sar_safe_grd"][[task in names for names in tasks]].tolist()
            for task in ("wave", "wind")}


def _select(source: Path, variable: str, safes: pa.Array) -> pd.DataFrame:
    """Rows of one curated dataset whose GRD SAFE is listed, with the TEST column names."""
    _, param, parameters, *_ = VARIABLES[variable]
    product = CURATED_RE.fullmatch(source.name).group(3)
    parameter = parameters.get(reference_kind(product))
    if parameter is None:
        raise ValueError(f"{source.name}: {product} has no {variable}")
    wanted = [*SAR_COLUMNS, *(f"ref_{name}" for name in REF_NAMES), parameter]
    missing = set(wanted) - set(pq.read_schema(source).names)
    if missing:
        raise ValueError(f"{source.name}: missing columns {sorted(missing)}")
    frame = pds.dataset(source).to_table(
        columns=wanted, filter=pc.field("sar_safe_grd").isin(safes)
    ).to_pandas(types_mapper={pa.int64(): pd.Int64Dtype()}.get)
    frame = frame.rename(columns={parameter: f"ref_{param}"})
    return frame.assign(ref_geometry=None, ref_product=product, source_dataset=source.name)


def build_test_frame(inputs, variable, safes) -> tuple[pd.DataFrame, list[dict]]:
    """TEST rows of a variable and, per input, the rows selected / kept.

    ``inputs`` are in priority order: a ``primary_key`` met again in a later one is dropped.
    """
    safes = pa.array(safes, pa.string())
    frames = [_select(Path(source), variable, safes) for source in inputs]
    frame = pd.concat([part for part in frames if len(part)] or frames[:1], ignore_index=True)
    kept = frame.drop_duplicates("primary_key", keep="first")
    counts = kept["source_dataset"].value_counts()
    sources = [{"file": Path(source).name, "path": str(source), "selected_rows": len(part),
                "kept_rows": int(counts.get(Path(source).name, 0)),
                "safes": int(part["sar_safe_grd"].nunique())}
               for source, part in zip(inputs, frames)]
    return kept.sort_values(["sar_time", "primary_key"], kind="stable",
                            ignore_index=True), sources


def name_by_reference(frame, variable) -> pd.DataFrame:
    """The TEST columns: ``ref_*`` values moved to the ``<ref>_*`` set of each row's reference."""
    kinds = frame["ref_product"].map(reference_kind)
    out = frame[[*SAR_COLUMNS, "ref_product", "source_dataset"]].copy()
    for kind in VARIABLES[variable][2]:
        for name, column in reference_columns(variable, kind).items():
            out[column] = frame[name].where(kinds == kind)
    return out[output_columns(variable)]


def refresh_paths(frame, archives: Archives) -> None:
    """Fill ``sar_path_*`` again: SAFEs are downloaded after the curation. In place."""
    for path_column, safe_column in SAFE_COLUMNS.items():
        # sar_safe_slc is <product folder>/<year>/<doy>/<SAFE> (spec)
        paths = {safe: archives.path(safe.rsplit("/", 1)[-1])
                 for safe in frame[safe_column].dropna().unique()}
        frame[path_column] = frame[safe_column].map(paths).astype(object)


def _schema(variable: str) -> pa.Schema:
    floats = {"incidence_angle", "elevation_angle", "ground_heading", "distance_to_coast", "lon",
              "lat", "time_delta_min", VARIABLES[variable][1]}

    def kind(column):
        name = column.split("_", 1)[1]
        if name == "time":
            return pa.timestamp("us")
        return pa.int64() if name == "flag" else pa.float64() if name in floats else pa.string()

    return pa.schema([(name, kind(name)) for name in output_columns(variable)])


def validate_test_file(path, variable) -> None:
    """Check a written TEST Parquet: columns, types, mandatory values, keys."""
    table = pq.read_table(path)
    if not table.schema.equals(_schema(variable)):
        raise ValueError(f"{path}: unexpected schema")
    if table.num_rows == 0:
        raise ValueError(f"{path}: no row")
    kinds = pd.Series(table["ref_product"].to_pylist()).map(reference_kind)
    if not set(kinds) <= set(VARIABLES[variable][2]):
        raise ValueError(f"{path}: unexpected reference {sorted(set(kinds))}")
    expected = {name: table.num_rows for name in (*SAR_COLUMNS, "source_dataset")
                if name not in NULLABLE}
    for kind in VARIABLES[variable][2]:
        rows = pa.array(kinds == kind)
        for name, column in reference_columns(variable, kind).items():
            filled = pc.is_valid(table[column])
            if pc.any(pc.and_not(filled, rows)).as_py():
                raise ValueError(f"{path}: {column} filled on a row of another reference")
            if name.removeprefix("ref_") not in REF_NULLABLE:
                expected[column] = pc.sum(rows).as_py()
        for column, bound in ((f"{kind}_lon", 180), (f"{kind}_lat", 90)):
            if (pc.max(pc.abs(table[column])).as_py() or 0) > bound:
                raise ValueError(f"{path}: {column} out of range")
    for name, count in expected.items():
        missing = count - pc.sum(pc.invert(pc.is_null(table[name], nan_is_null=True))).as_py()
        if missing:
            raise ValueError(f"{path}: {missing} missing values in {name}")
    if pc.count_distinct(table["primary_key"]).as_py() != table.num_rows:
        raise ValueError(f"{path}: repeated primary_key")
    if not all(key.startswith(f"{safe}_") for key, safe in zip(
            table["primary_key"].to_pylist(), table["sar_safe_grd"].to_pylist())):
        raise ValueError(f"{path}: primary_key does not start with sar_safe_grd")


def missing_values(frame, variable) -> dict[str, int]:
    """Missing values per TEST column, the ``<ref>_*`` ones over the rows of that reference."""
    counts = {name: int(frame[name].isna().sum()) for name in SAR_COLUMNS}
    for kind, part in frame.groupby(frame["ref_product"].map(reference_kind)):
        counts.update({column: int(part[name].isna().sum())
                       for name, column in reference_columns(variable, kind).items()})
    return {name: count for name, count in counts.items() if count}


def _attributes(recipe, variable, sources, frame) -> dict[str, str]:
    task, param, parameters, units, *_ = VARIABLES[variable]
    kinds = {kind: [] for kind in parameters}
    for source in sources:
        if source["kept_rows"]:
            kinds[reference_kind(CURATED_RE.fullmatch(source["file"]).group(3))].append(
                source["file"])
    inherited = pq.read_schema(sources[0]["path"]).metadata or {}
    return {
        **{f"source {kind}": json.dumps(files) for kind, files in kinds.items() if files},
        "source ancillary datasets": inherited.get(
            b"source ancillary datasets", b"see the source curated datasets").decode(),
        "library used to produce the parquet": "soba_reference_repo",
        "library version": library_version(),
        "creation date": recipe["production_date"],
        "soba_format_specification": SPEC_URL,
        "soba_format_specification_version": spec.SPEC_VERSION,
        "soba_split": "test",
        "soba_task": variable,
        "soba_selection": f"GRD SAFEs listed for the task {task!r} in {recipe['safe_list'].name}"
                          f" (sha256 {sha256(recipe['safe_list'])})",
        "soba_field_units": json.dumps({
            name: unit for kind in parameters
            for name, unit in ((f"{kind}_{param}", units), (f"{kind}_distance_to_coast", "km"))}),
        "soba_missing_values": json.dumps(missing_values(frame, variable)),
        "dataset_version": recipe["version"],
    }


def write_report(path, frame, variable, sources, recipe, output) -> Path:
    """Interactive HTML page of a TEST Parquet (template of the producer reports)."""
    _, param, _, _, label, bins = VARIABLES[variable]
    column = f"ref_{param}"  # one histogram for the rows of every reference
    variables = [(column, label, bins)]
    subsets, data = [{"id": "ALL", "level": 0, "parent": None}], {"ALL": None}
    data["ALL"] = aggregate(frame, variables)
    for product, part in frame.groupby("ref_product"):
        subsets.append({"id": product, "level": 1, "parent": "ALL"})
        data[product] = aggregate(part, variables)
        for unit, rows in part.groupby(part["primary_key"].str[:3]):
            subsets.append({"id": f"{product} / {unit}", "level": 2, "parent": product})
            data[f"{product} / {unit}"] = aggregate(rows, variables, with_map=False)
    title = (f"IW {variable} {recipe['version']} — reference test dataset report "
             f"({recipe['production_date']})")
    payload = {
        "title": title, "kind": "test dataset", "product": VARIABLES[variable][0],
        "curated": False,
        "version": recipe["version"], "production_date": recipe["production_date"],
        "variables": [{"id": column, "label": label, "bins": list(bins)}],
        "subsets": subsets, "groups": [{"id": "kept", "label": "Test rows"}],
        "months": sorted(data["ALL"]["monthly"]), "data": {"kept": data}, "cascade": [],
        "files": [{"catalogue": source["file"].split("_")[0], "file": source["file"],
                   "input": source["selected_rows"], "rows": source["kept_rows"]}
                  for source in sources],
        "columns": column_conformity([path]), "previous": None,
    }
    page = (_TEMPLATE.read_text(encoding="utf-8")
            .replace("__TITLE__", html.escape(title)).replace("__PLOTLY__", PLOTLY_JS)
            .replace("__PAYLOAD__", json.dumps(payload, separators=(",", ":"))
                     .replace("</", "<\\/")))
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(page, encoding="utf-8")
    return output


def run_iw_test_recipe(recipe_path) -> int:
    """Write the TEST Parquets, their HTML pages and the manifest in a new ``output_dir``."""
    recipe = read_recipe(recipe_path)
    listed = read_safe_list(recipe["safe_list"])
    root = recipe["output_dir"]
    root.mkdir(parents=True)  # never overwrite a run
    shutil.copyfile(recipe_path, root / "recipe.toml")
    shutil.copyfile(recipe["safe_list"], root / recipe["safe_list"].name)
    archives = Archives(**recipe["archives"]) if recipe.get("archives") else None
    manifest = {"status": "running", "kind": KIND, "version": recipe["version"],
                "production_date": recipe["production_date"], "library": library_version(),
                "recipe": str(Path(recipe_path).resolve()), "safe_list": str(recipe["safe_list"]),
                "safe_list_sha256": sha256(recipe["safe_list"]), "datasets": []}
    try:
        for item in recipe["datasets"]:
            variable = item["variable"]
            safes = listed[VARIABLES[variable][0]]
            frame, sources = build_test_frame(item["inputs"], variable, safes)
            if archives:
                refresh_paths(frame, archives)
            found = set(frame["sar_safe_grd"])
            table = pa.Table.from_pandas(name_by_reference(frame, variable), _schema(variable),
                                         preserve_index=False)
            table = table.replace_schema_metadata(_attributes(recipe, variable, sources, frame))
            path = root / (f"S1_reference_test_dataset_IW_{recipe['production_date']}_{variable}"
                           f"_{recipe['version']}.parquet")
            pq.write_table(table, path, compression="zstd")
            validate_test_file(path, variable)
            report = write_report(path, frame, variable, sources, recipe,
                                  root / "report" / f"{path.stem}.html")
            manifest["datasets"].append({
                "variable": variable, "file": path.name, "sha256": sha256(path),
                "report": str(report.relative_to(root)), "rows": len(frame),
                "safes_listed": len(safes), "safes_found": len(found),
                "safes_without_row": sorted(set(safes) - found),
                "rows_dropped_same_primary_key":
                    sum(s["selected_rows"] - s["kept_rows"] for s in sources),
                "missing_values": missing_values(frame, variable),
                "rows_per_product": {k: int(n) for k, n in
                                     frame["ref_product"].value_counts().items()},
                "sources": sources})
            print(f"TEST:   {path} ({len(frame):,} rows, {len(found):,}/{len(safes):,} SAFEs)")
        manifest["status"] = "complete"
    except Exception as error:
        manifest.update({"status": "failed", "error": str(error)})
        raise
    finally:
        (root / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return 0
