"""Build the standard SOBA report and figures for HSCAT reference datasets."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from matplotlib import pyplot as plt

from soba_reference_repo.reports.hscat_coverage import plot_platform_coverage
from soba_reference_repo.reports.latex import ASSET_DIR, _path, stage_latex_assets
from soba_reference_repo.reports.plotting import (
    MISSION_COLORS, finish_density_map, plot_mission_distribution,
)
from soba_reference_repo.positions import position_columns

MISSION_RE = re.compile(r"^(?:.*/)?(S1[A-D])")


def _mission_series(frame):
    if "_curation_mission" in frame:
        missions = frame["_curation_mission"].astype("string")
    else:
        missions = frame["sar_safe_slc"].astype("string").str.extract(MISSION_RE, expand=False)
    if missions.isna().any():
        raise ValueError("could not identify Sentinel-1 mission from sar_safe_slc")
    return missions


def _annual_tick_indices(months):
    """Return readable January ticks plus the final month for a monthly series."""
    indices = list(range(0, len(months), 12))
    if months and indices[-1] != len(months) - 1:
        indices.append(len(months) - 1)
    return indices


def plot_hscat_figures(test_path, variable, output_dir, batch_size=65_536, *, curated=False,
                       column_map=None):
    """Create coverage, monthly-count, and reference-value figures by Parquet batch."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    def _column(name):
        return (column_map or {}).get(name, name)

    value_column = (
        {"windspeed": "ref_param_2", "winddirection": "ref_param_1"}
        if curated
        else {"windspeed": "scat_windspeed", "winddirection": "scat_winddirection"}
    ).get(variable)
    if value_column is None:
        raise ValueError(f"unsupported HSCAT variable: {variable}")
    if curated:
        # Plot both native variables, regardless of recipe selection.
        value_column = _column("ref_param_2")
    mission_column = "_curation_mission" if curated else "sar_safe_slc"
    parquet = pq.ParquetFile(test_path)
    lon_column, lat_column = position_columns(parquet.schema_arrow.names)
    required = [lon_column, lat_column, "sar_time", mission_column, value_column]
    if curated:
        required.extend([_column("ref_param_1"), "ref_id"])
    missing = set(required) - set(parquet.schema_arrow.names)
    if missing:
        raise ValueError(f"HSCAT TEST file lacks figure columns: {sorted(missing)}")

    coverage_path = output_dir / "sar_coverage.png"
    monthly_path = output_dir / "monthly_rows.png"
    distribution_path = output_dir / ("scat_wind_distributions.png" if curated
                                      else f"scat_{variable}_distribution.png")
    monthly_counts = Counter()
    mission_counts = Counter()
    min_value, max_value = np.inf, -np.inf
    density = None
    figure, axis = plt.subplots(figsize=(10, 5))
    for batch in parquet.iter_batches(batch_size=batch_size, columns=required):
        frame = batch.to_pandas()
        missions = _mission_series(frame)
        lon = pd.to_numeric(frame[lon_column], errors="coerce").to_numpy(dtype=float)
        lat = pd.to_numeric(frame[lat_column], errors="coerce").to_numpy(dtype=float)
        values = pd.to_numeric(frame[value_column], errors="coerce").to_numpy(dtype=float)
        finite_coordinates = np.isfinite(lon) & np.isfinite(lat)
        finite_values = np.isfinite(values)
        if not curated and not (finite_coordinates.all() and finite_values.all()):
            raise ValueError("HSCAT TEST figure inputs contain non-finite values")
        if curated:
            cells = axis.hexbin(
                lon[finite_coordinates], lat[finite_coordinates], gridsize=360,
                extent=(-180, 180, -90, 90), mincnt=0, linewidths=0,
            )
            if density is None:
                density = cells
            else:
                density.set_array(density.get_array() + cells.get_array())
                cells.remove()
        else:
            axis.scatter(
                lon[finite_coordinates], lat[finite_coordinates],
                s=3, alpha=0.55, color="#526F85", linewidths=0,
            )
        # Counts describe all Curated rows; each plot uses its available finite inputs.
        mission_counts.update(missions.tolist())
        months = pd.to_datetime(frame["sar_time"], utc=True).dt.strftime("%Y-%m")
        monthly_counts.update(zip(months.tolist(), missions.tolist(), strict=True))
        if finite_values.any():
            min_value = min(min_value, float(values[finite_values].min()))
            max_value = max(max_value, float(values[finite_values].max()))
    if not mission_counts:
        plt.close(figure)
        raise ValueError("HSCAT TEST file has no rows for report figures")
    axis.set(
        xlim=(-180, 180),
        ylim=(-90, 90),
        xlabel="Longitude (degrees)",
        ylabel="Latitude (degrees)",
        title="Sentinel-1 WV coverage",
    )
    axis.grid(alpha=0.2)
    figure.tight_layout()
    if curated:
        finish_density_map(figure, axis, density)
    legacy_coverage = output_dir / "sar_coverage_global.png" if curated else coverage_path
    figure.savefig(legacy_coverage, dpi=150)
    plt.close(figure)
    if curated:
        plot_platform_coverage(test_path, coverage_path, batch_size=batch_size)

    present = sorted(mission_counts)
    months = sorted({month for month, _ in monthly_counts})
    figure, axis = plt.subplots(figsize=(10, 5))
    month_positions = np.arange(len(months))
    bottom = np.zeros(len(months), dtype=np.int64)
    for mission in present:
        heights = np.asarray([monthly_counts[(month, mission)] for month in months], dtype=np.int64)
        axis.bar(
            month_positions,
            heights,
            bottom=bottom,
            width=0.85,
            color=MISSION_COLORS[mission],
            label=mission,
        )
        bottom += heights
    axis.legend()
    count_label = "Curated rows" if curated else "TEST rows"
    axis.set(xlabel="SAR month", ylabel=count_label, title=f"{count_label} by month")
    tick_indices = _annual_tick_indices(months)
    axis.set_xticks(tick_indices, [months[index] for index in tick_indices])
    axis.tick_params(axis="x", labelrotation=45)
    axis.grid(axis="y", alpha=0.2)
    figure.tight_layout()
    figure.savefig(monthly_path, dpi=150)
    plt.close(figure)

    if not np.isfinite([min_value, max_value]).all():
        min_value, max_value = 0.0, 1.0
    elif min_value == max_value:
        min_value, max_value = min_value - 0.5, max_value + 0.5
    variables = ["windspeed", "winddirection"] if curated else [variable]
    edges_by_variable = {
        name: np.linspace(0, 360, 37) if name == "winddirection"
        else np.linspace(min_value, max_value, 41)
        for name in variables
    }
    columns = {name: _column("ref_param_2" if name == "windspeed" else "ref_param_1")
               if curated else value_column for name in variables}
    histograms = {
        name: {mission: np.zeros(len(edges_by_variable[name]) - 1, dtype=np.int64)
               for mission in present} for name in variables
    }
    for batch in parquet.iter_batches(
        batch_size=batch_size, columns=[mission_column, *columns.values()]
    ):
        frame = batch.to_pandas()
        missions = _mission_series(frame).to_numpy()
        for name in variables:
            values = pd.to_numeric(frame[columns[name]], errors="coerce").to_numpy(dtype=float)
            for mission in present:
                selected = values[(missions == mission) & np.isfinite(values)]
                if selected.size:
                    histograms[name][mission] += np.histogram(
                        selected, bins=edges_by_variable[name],
                    )[0]
    figure, axes = plt.subplots(len(variables), 1, figsize=(9, 8.2) if curated else (9, 5.0))
    for axis, name in zip(np.atleast_1d(axes), variables, strict=True):
        plot_mission_distribution(axis, histograms[name], edges_by_variable[name], MISSION_COLORS)
        if name == "windspeed":
            xlabel, title = "HSCAT wind speed (m/s)", "Wind-speed distribution"
        else:
            xlabel, title = "HSCAT wind direction (degrees)", "Wind-direction distribution"
            axis.set_xlim(0, 360)
        axis.set(xlabel=xlabel, title=title)
        if curated:
            axis.set_ylabel("Curated rows per mission (%)")
            if axis.get_legend() is not None:
                axis.legend(loc="upper center", bbox_to_anchor=(0.5, -0.2),
                            ncol=2, frameon=False, fontsize=9)
        axis.grid(axis="y", alpha=0.2)
    figure.tight_layout(h_pad=5.5, rect=(0, 0.08 if curated else 0.18, 1, 1))
    extra_figures = {}
    if curated:
        figure.canvas.draw()
        for axis, name in zip(np.atleast_1d(axes), variables, strict=True):
            path = output_dir / f"scat_{name}_distribution.png"
            bounds = axis.get_tightbbox(figure.canvas.get_renderer())
            bounds = bounds.transformed(figure.dpi_scale_trans.inverted()).expanded(1.04, 1.08)
            figure.savefig(path, dpi=180, bbox_inches=bounds)
            if name == "windspeed":
                distribution_path = path
            else:
                extra_figures["reference_direction_distribution"] = path
    else:
        figure.savefig(distribution_path, dpi=180)
    plt.close(figure)
    return {
        "coverage": coverage_path,
        **({"coverage_legacy": legacy_coverage,
            "coverage_svg": coverage_path.with_suffix(".svg")} if curated else {}),
        "monthly_rows": monthly_path,
        "reference_distribution": distribution_path,
        **extra_figures,
        "mission_counts": dict(sorted(mission_counts.items())),
    }


def _tex(value):
    replacements = {
        "\\": r"\textbackslash{}",
        "&": r"\&",
        "%": r"\%",
        "$": r"\$",
        "#": r"\#",
        "_": r"\_",
        "{": r"\{",
        "}": r"\}",
    }
    return "".join(replacements.get(character, character) for character in str(value))


def _rows(items):
    return "\n".join(f"{item} \\\\" for item in items)


def _filter_expression(clauses):
    expressions = []
    symbols = {
        "eq": "==",
        "gt": "greater than",
        "ge": "at least",
        "lt": "less than",
        "le": "at most",
    }
    for clause in clauses:
        column, operation = clause[:2]
        if operation in {"date_gt", "date_lt"}:
            direction = "later" if operation == "date_gt" else "earlier"
            expressions.append(
                f"{_tex(column)} is strictly {direction} than 00:00 UTC on {_tex(clause[2])}"
            )
        elif operation == "imagette_circstd_le":
            identity, threshold = clause[2]
            expressions.append(
                f"circular population STD of {_tex(column)} per normalized "
                f"{_tex(identity)} imagette at most {threshold} degrees"
            )
        elif operation in {"abs_diff_le", "angle_diff_le"}:
            other, threshold = clause[2]
            left, right = _tex(column), _tex(other)
            if operation == "abs_diff_le":
                expressions.append(f"abs({left} - {right}) {symbols['le']} {threshold}")
            else:
                expressions.append(
                    f"circular difference ({left}, {right}) {symbols['le']} "
                    f"{threshold} degrees"
                )
        elif operation in symbols:
            expressions.append(f"{_tex(column)} {symbols[operation]} {clause[2]}")
        elif operation == "present":
            expressions.append(f"{_tex(column)} is present")
        elif operation in {"in", "not_in"}:
            values = ", ".join(repr(value) for value in clause[2])
            verb = "in" if operation == "in" else "present and not in"
            expressions.append(f"{_tex(column)} {verb} {{{_tex(values)}}}")
        elif operation == "qd_flagged":
            expressions.append(
                f"SLC or OCN SAFE ({_tex(' and '.join(clause[2]))}) "
                f"not in the ESA quality-disclaimer list"
            )
        else:
            expressions.append(_tex(str(clause)))
    return " and ".join(expressions)


def _filter_tables(sources):
    missions = [source["mission"] for source in sources]
    rule_steps = {source["mission"]: source.get("quality_filter_steps", []) for source in sources}
    ids = list(dict.fromkeys(step["id"] for steps in rule_steps.values() for step in steps))
    row_end = " " + chr(92) * 2
    tables = [r"\textbf{Common quality filters (same rule for every mission):}"]
    rows = []
    mission_specific_rows = []
    for rule_id in ids:
        steps = [
            next((step for step in rule_steps[mission] if step["id"] == rule_id), None)
            for mission in missions
        ]
        available = [step for step in steps if step is not None]
        if not available:
            continue
        signatures = {
            (step["name"], repr(step.get("clauses", []))) for step in available
        }
        if len(available) == len(missions) and len(signatures) == 1:
            name = available[0]["name"]
            expression = _filter_expression(available[0].get("clauses", []))
            rule = r"\texttt{" + expression + "}"
            rows.append(f"    {_tex(name)} & {rule}{row_end}")
        else:
            for mission, step in zip(missions, steps, strict=True):
                if step is None:
                    continue
                expression = _filter_expression(step.get("clauses", []))
                rule = r"\texttt{" + expression + "}"
                mission_specific_rows.append(
                    f"    {mission} & {_tex(step['name'])} & {rule}{row_end}"
                )
    if rows:
        tables.extend(
            [
                r"\begin{longtable}{@{}p{4.1cm}p{10.2cm}@{}}",
                r"\caption{Common quality-filter rules.\label{tab:common_filters}}" + row_end,
                r"\toprule",
                r"\textbf{Filter} & \textbf{Rule on source catalogue}" + row_end,
                r"\midrule",
                r"\endfirsthead",
                r"\toprule",
                r"\textbf{Filter} & \textbf{Rule on source catalogue}" + row_end,
                r"\midrule",
                r"\endhead",
                r"\bottomrule",
                r"\endlastfoot",
                *rows,
                r"\end{longtable}",
            ]
        )
        if any("angle_diff_le" in repr(step.get("clauses", []))
               for steps in rule_steps.values() for step in steps):
            tables.append(
                r"\emph{Circular direction difference:} the shortest angular distance "
                r"on a 0--360 degree circle."
            )
    if mission_specific_rows:
        tables.extend(
            [
                r"\newpage",
                r"\begin{table}[H]",
                r"\centering",
                r"\caption{Mission-specific quality filters.}",
                r"\label{tab:mission_filters}",
                r"{\small",
                r"\begin{tabular}{@{}p{1.6cm}p{4.1cm}p{10.3cm}@{}}",
                r"\toprule",
                r"\textbf{Mission} & \textbf{Filter} & \textbf{Rule on source catalogue}"
                + row_end,
                r"\midrule",
                *mission_specific_rows,
                r"\bottomrule",
                r"\end{tabular}",
                r"}",
                r"\end{table}",
            ]
        )
    tables.append(r"\textbf{Sequential counts by mission (Remaining / removed):}")
    header = " & ".join(
        [r"\textbf{Filter}", *(r"\textbf{" + mission + "}" for mission in missions)]
    )
    count_rows = []
    for rule_id in ids:
        steps = [
            next((step for step in rule_steps[mission] if step["id"] == rule_id), None)
            for mission in missions
        ]
        varying_rule = (
            len({(step["name"], repr(step.get("clauses", []))) for step in steps if step}) > 1
            or any(step is None for step in steps)
        )
        name = (
            "SAR acquisition start-date cutoff (mission-specific)"
            if rule_id == "sar_start" and varying_rule
            else next((step["name"] for step in steps if step), rule_id)
        )
        counts = [
            f"{step['remaining']:,} / {step['removed']:,}" if step else "--" for step in steps
        ]
        count_rows.append("    " + " & ".join([_tex(name), *counts]) + row_end)
    widths = "".join("p{3cm}" for _ in missions)
    tables.extend(
        [
            rf"\begin{{longtable}}{{@{{}}p{{5cm}}{widths}@{{}}}}",
            r"\caption{Sequential quality-filter counts by mission.\label{tab:quality_filters}}"
            + row_end,
            r"\toprule",
            header + row_end,
            r"\midrule",
            r"\endfirsthead",
            r"\toprule",
            header + row_end,
            r"\midrule",
            r"\endhead",
            r"\bottomrule",
            r"\endlastfoot",
            *count_rows,
            r"\end{longtable}",
        ]
    )
    return "\n".join(tables)


def build_hscat_report(test_path, target_path, manifest, summary, figures, report_dir):
    """Fill the standard SOBA reference-report template without a merge export."""
    report_dir = Path(report_dir)
    assets_name = f"images_{Path(test_path).stem}"
    stage_latex_assets(ASSET_DIR / "latex", report_dir / assets_name)
    template_path = ASSET_DIR / "latex" / "hscat_test_template.tex"
    text = template_path.read_text(encoding="utf-8")
    schema = pq.read_schema(test_path)
    metadata = schema.metadata or {}
    variable = manifest["reference_variable"]
    value_column = "scat_windspeed" if variable == "windspeed" else "scat_winddirection"
    units = "m/s" if variable == "windspeed" else "degrees"
    figure_paths = {
        "COVERAGE_FIGURE": Path(figures["coverage"]).relative_to(report_dir).as_posix(),
        "MONTHLY_FIGURE": Path(figures["monthly_rows"]).relative_to(report_dir).as_posix(),
        "WINDSPEED_FIGURE": Path(figures["reference_distribution"])
        .relative_to(report_dir)
        .as_posix(),
    }
    row_end = r" \\"
    version_rows = []
    for source in manifest["sources"]:
        curated_name = Path(source["curated_path"]).name
        details = f"Saves {source['curated_rows']:,} rows after the configured curation rule(s)."
        version_rows.append(
            f"{_path(curated_name)} & {manifest['production_date']} & "
            f"{_tex(details)} {row_end}"
        )
    mission_rows = [
        f"{mission} & {count:,} \\\\" for mission, count in figures["mission_counts"].items()
    ]
    metadata_rows = []
    for key in (
        b"source scat",
        b"source ancillary datasets",
        b"library used to produce the parquet",
        b"library version",
        b"creation date",
    ):
        value = metadata.get(key, b"")
        if isinstance(value, bytes):
            value = value.decode("utf-8", errors="replace")
        metadata_rows.append(f"\\texttt{{{_tex(key.decode())}}} & {_tex(value)} \\\\")

    descriptions = {
        "primary_key": "SLC SAFE identifier, imagette suffix, and reference coordinates.",
        "sar_time": "UTC SAR acquisition time, rounded down to whole seconds.",
        "sar_incidence_angle": "SAR incidence angle in degrees.",
        "sar_elevation_angle": "SAR elevation angle in degrees.",
        "sar_ground_heading": "SAR ground heading in degrees.",
        "sar_safe_slc": "SLC SAFE identifier, including the WV imagette suffix.",
        "sar_safe_ocn": "OCN SAFE identifier, including the WV imagette suffix.",
        "scat_lon": "HSCAT reference longitude in degrees.",
        "scat_lat": "HSCAT reference latitude in degrees.",
        "scat_time": "UTC HSCAT reference time, rounded down to whole seconds.",
        "scat_windspeed": "HSCAT wind speed in metres per second.",
        "scat_winddirection": "HSCAT wind direction in degrees clockwise from north.",
    }
    groups = [
        (
            "Identification",
            [
                name
                for name in ("primary_key", "sar_safe_slc", "sar_safe_ocn")
                if name in schema.names
            ],
        ),
        (
            "SAR geometry",
            [
                name
                for name in schema.names
                if name.startswith("sar_") and name not in {"sar_safe_slc", "sar_safe_ocn"}
            ],
        ),
        ("Reference (HSCAT)", [name for name in schema.names if name.startswith("scat_")]),
    ]
    column_rows = []
    for group, names in groups:
        if not names:
            continue
        column_rows.append(r"\multicolumn{3}{l}{\textbf{" + _tex(group) + "}}" + row_end)
        for name in names:
            column_rows.append(
                rf"\texttt{{{_tex(name)}}} & {_tex(schema.field(name).type)} & "
                rf"{_tex(descriptions.get(name, 'Source catalogue value.'))} \\"
            )
    incomplete_rows = manifest.get("excluded_incomplete_rows", 0)
    duplicate_rows = manifest.get("excluded_duplicate_key_rows", 0)
    excluded = [
        f"Incomplete or non-finite required output fields & {incomplete_rows:,}" + row_end,
        f"Rows with globally duplicated primary keys & {duplicate_rows:,}" + row_end,
    ]
    stats = [
        ("Minimum", f"{summary['min']:.4g} {units}"),
        ("Maximum", f"{summary['max']:.4g} {units}"),
        ("Mean", f"{summary['mean']:.4g} {units}"),
        ("Median", f"{summary['median']:.4g} {units}"),
        ("Rows", f"{summary['rows']:,}"),
    ]
    stats_table = "\n".join(
        [
            r"\begin{table}[H]\centering",
            r"\caption{Summary statistics for " + _tex(value_column) + f" ({units})" + r"}",
            r"\label{tab:reference_stats}",
            r"\begin{tabular}{lr}",
            r"\toprule",
            r"\textbf{Statistic} & \textbf{Value}" + row_end,
            r"\midrule",
            *(f"{_tex(label)} & {_tex(value)} \\\\" for label, value in stats),
            r"\bottomrule",
            r"\end{tabular}",
            r"\end{table}",
        ]
    )
    target_path = Path(target_path)
    source_lines = "\n".join(
        rf"        \item \path|{Path(item['path']).name}| — {item['mission']}: "
        rf"{item['input_rows']:,} input rows, {item['curated_rows']:,} curated rows"
        for item in manifest["sources"]
    )
    process_steps = "\n".join(
        [
            r"    \item Apply the configured HSCAT curation rule independently "
            "to each source catalogue.",
            r"    \item Save one Curated Parquet per Sentinel-1 mission; "
            "retain each separate file in the run output.",
            r"    \item Combine Curated sources in temporary storage, exclude all "
            "globally duplicated keys, then remove the temporary file.",
            r"    \item Write TEST and TARGET in batches; verify their ordered, "
            "unique primary keys match.",
            r"    \item Generate the three figures and compile this report when requested.",
        ]
    )
    config_text = "\n".join(
        [
            "reference: HSCAT",
            f"variable: {variable}",
            f"production_date: {manifest['production_date']}",
            f"version: {manifest['version']}",
            f"target_file: {Path(target_path).name}",
            "curated_outputs: one separate Parquet per mission",
            "merged_curated_output: not exported",
            "temporary_merge: removed after TEST/TARGET generation",
            "duplicate_primary_key_policy: exclude every row for globally duplicated keys",
            f"accepted_rows: {summary['rows']:,}",
        ]
    )
    mapping = {
        "STYLE_FILE": f"{assets_name}/soba",
        "GRAPHICS_DIRECTORY": assets_name,
        "DATASET_NAME": "HSCAT windspeed" if variable == "windspeed" else "HSCAT winddirection",
        "SCOPE_TEXT": (
            "This document describes a Sentinel-1 WV TEST dataset paired with independent "
            "HSCAT reference observations. It documents the dataset contents and the method "
            "used to produce TEST and TARGET files from the co-aligned catalogues."
        ),
        "FILE_VERSION_ROW": "\n".join(version_rows),
        "GENERAL_DESCRIPTION": (
            "Sentinel-1 WV observations paired with KNMI HSCAT HY-2 25 km reference data. "
            "The run applies mission-specific SAR time bounds alongside configured wind-speed, "
            "circular wind-direction, ice-probability and reference-flag rules."
        ),
        "COVERAGE_DESCRIPTION": (
            "The map shows every retained Sentinel-1 WV matchup location in the TEST dataset."
        ),
        **figure_paths,
        "COVERAGE_CAPTION": (
            "Global spatial distribution of all retained Sentinel-1 WV matchups in the TEST "
            "dataset, shown in one color."
        ),
        "MONTHLY_DESCRIPTION": (
            "This figure shows retained TEST rows by SAR acquisition month, stacked by mission."
        ),
        "MONTHLY_CAPTION": "Monthly count of retained HSCAT matchups, stacked by mission.",
        "REFERENCE_DESCRIPTION": (
            f"Colored step lines compare HSCAT {variable} by mission using shared bins. "
            "Each mission is normalized to a percentage of its TEST rows, and the legend "
            "shows each sample size."
        ),
        "REFERENCE_CAPTION": (
            f"Normalized HSCAT {variable} step histograms by mission."
        ),
        "REFERENCE_STATS_TABLE": stats_table,
        "TEST_COLUMNS": "\n".join(column_rows),
        "SAMPLING_NOTE": (
            r"\noindent\textbf{Sampling point.} SAR geometry and HSCAT reference values "
            r"come from the co-aligned source catalogue."
        ),
        "METADATA_ROWS": "\n".join(metadata_rows),
        "SELECTED_PRODUCTS": (
            "The run uses the HSCAT reference product listed for each mission below."
        ),
        "SOURCE_FILES": source_lines,
        "REFERENCE_PRODUCT": (
            "KNMI-HSCAT-HY2-25km, HSCAT wind speed in metres per second."
            if variable == "windspeed"
            else "KNMI-HSCAT-HY2-25km, HSCAT wind direction in degrees."
        ),
        "SELECTION_INTRO": (
            "The catalogues use mission-specific SAR date bounds; no additional "
            "spatial selection is applied."
        ),
        "GEO_CRITERION": "No additional geographic filter is applied.",
        "TIME_CRITERION": (
            "SAR acquisition timestamps must satisfy the mission-specific UTC "
            "date bounds listed below."
        ),
        "KEY_FORMULA": r"the source \texttt{primary\_key} field",
        "FILTER_INTRO": (
            "The configured quality filters are applied independently to each mission catalogue."
        ),
        "QUALITY_FILTER_TABLES": _filter_tables(manifest["sources"]),
        "MISSION_ROWS": "\n".join(mission_rows),
        "ROW_COUNT": f"{summary['rows']:,}",
        "EXCLUSION_ROWS": "\n".join(excluded),
        "PROCESS_STEPS": process_steps,
        "COMMAND_INTRO": "The dataset was generated with the repository recipe-based command.",
        "COMMAND": "soba_create_test_dataset --recipe recipe.toml",
        "CONFIG_INTRO": (
            "Run settings follow. Curated inputs remain separate; the merged file is not exported."
        ),
        "RUN_CONFIG": config_text,
    }
    for key, value in mapping.items():
        text = text.replace(f"@@{key}@@", str(value))
    leftovers = re.findall(r"@@[A-Z_]+@@", text)
    if leftovers:
        raise ValueError(f"unfilled HSCAT report template fields: {sorted(set(leftovers))}")
    tex_path = report_dir / f"{Path(test_path).stem}.tex"
    tex_path.write_text(text, encoding="utf-8")
    return tex_path
