"""The Curated wave buoy report: figures, LaTeX and optional PDF of a buoy curated run.

Reads the manifest and the Curated Parquet files written by
:func:`soba_reference_repo.curation.run.run_curate_recipe` for ``reference = "buoy"`` and builds
one document with the shared curated template (``build_curated_report``, ``product="BUOY"``).
The buoy curation only applies the rules of its recipe (the SAR date rules for now), so the
document shows what they removed and the buoy values as the files give them.
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from matplotlib import pyplot as plt

from soba_reference_repo.reports.wv_catalogue import (
    COALIGN_DESCRIPTIONS,
    coalign_coverage_blocks,
    coalign_monthly_blocks,
    read_coalign_frame,
)
from soba_reference_repo.reports.curated import build_curated_report
from soba_reference_repo.reports.latex import (
    ASSET_DIR, compile_pdf, purge_latex_byproducts, stage_latex_assets,
)
from soba_reference_repo.reports.plotting import (
    figure_coverage, figure_distribution, figure_monthly,
)

DOCUMENT_STEM = "S1_curated_WV_BUOY"
VALUE_COLUMN = "swh_buoy"
FIELD_DESCRIPTIONS = {
    **COALIGN_DESCRIPTIONS,
    "ERA5_Wind_Speed": "ERA5 reanalysis 10 m wind speed at the reference point and time, in m/s.",
    "ERA5_Wind_Direction": ("ERA5 reanalysis 10 m wind direction, towards, in degrees clockwise "
                            "from north."),
    "WW3_Hs": ("WAVEWATCH III (CCI sea state run GLOB-30M) significant wave height at the "
               "reference point and time, in m."),
    "WW3_Tp": "WAVEWATCH III peak wave period (1 / peak frequency), in s.",
    "bathymetry": ("GEBCO water depth at the reference point, in m: positive in water, negative "
                   "on land."),
    "sea_ice_concentration": ("Bremen ASI AMSR2 sea ice concentration at the reference point, "
                              "as a fraction from 0 to 1."),
    "imerg_rainrate": "IMERG rain rate at the reference point and time, in mm/h.",
    "_curation_mission": "Sentinel-1 mission identifier recorded during curation.",
    "_curation_row": "Zero-based row number in the original source Parquet.",
}
REFERENCE_TEXT = ("in situ wave buoy records of the CMEMS in situ wave collection (CERSAT/SIAM "
                  "daily files, reprocessed and near real time)")
GENERAL_DESCRIPTION = (
    "Copernicus/ESA Sentinel-1 Level-2 Ocean (OCN), Wave Mode observations are first matched in "
    "space and time to wave buoy records, then the date selection of the recipe keeps the matches "
    "of the evaluation period. No quality filter is applied to the buoy values: empty heights, "
    "fill values and the quality flags are kept as the files give them.")
_PRODUCT = re.compile(r"_(?:SV|DV|SH|DH)_(?P<product>.+)_\d+\.\d+\.parquet$")


def _short_name(path) -> str:
    """Satellite, polarization and dates of a catalogue file name, short enough for a line."""
    found = re.match(r"(S1[A-D])_coaligned_catalogue_WV_(\d{8})_(\d{8})_\d{8}_(\w{2})_",
                     Path(path).name)
    return f"{found[1]} {found[4]} {found[2]}-{found[3]}" if found else Path(path).name


def _entries(sources) -> list[dict]:
    """One entry per Curated Parquet, in the form ``read_coalign_frame`` reads."""
    entries = []
    for item in sources:
        path = Path(item["curated_path"])
        found = _PRODUCT.search(path.name)
        entries.append({"path": path, "schema": pq.read_schema(path), "sat": item["mission"],
                        "product": found["product"] if found else path.stem, "kind": "BUOY"})
    return entries


def _initial_values(sources) -> np.ndarray:
    parts = [pq.read_table(item["path"], columns=[VALUE_COLUMN]).column(0)
             .to_numpy(zero_copy_only=False).astype(float) for item in sources]
    return np.concatenate(parts) if parts else np.array([])


def figure_initial_vs_final(initial, final, path) -> Path | None:
    """Overlay the buoy Hs of the source catalogues and of the curated files (rows, %)."""
    initial, final = initial[np.isfinite(initial)], final[np.isfinite(final)]
    if initial.size == 0:
        return None
    low, high = float(initial.min()), float(initial.max())
    if low == high:
        low, high = low - 0.5, high + 0.5
    edges = np.linspace(low, high, 61)
    figure, axis = plt.subplots(figsize=(9, 5.0))
    width = edges[1] - edges[0]
    for values, color, name in ((initial, "#cccccc", "source / initial"),
                                (final, "#0072B2", "curated / final")):
        counts = np.histogram(values, bins=edges)[0]
        percent = counts * (100.0 / values.size) if values.size else counts * 0.0
        axis.bar(edges[:-1] + width / 2, percent, width=width, color=color,
                 label=f"{name} (n={values.size:,})")
    axis.set(xlabel="Buoy significant wave height (m)", ylabel="Rows (%)",
             title="Buoy Hs: initial (source) vs final (curated)")
    axis.legend(frameon=False)
    axis.grid(axis="y", alpha=0.2)
    figure.tight_layout()
    figure.savefig(path, dpi=150)
    plt.close(figure)
    return Path(path)


def _figure_block(name, caption, label) -> str:
    return "\n".join([r"\begin{figure}[H]\centering",
                      rf"\includegraphics[width=0.9\textwidth]{{{name}}}",
                      rf"\caption{{{caption}}}", rf"\label{{{label}}}", r"\end{figure}"])


def build_buoy_run_report(run_dir, *, compile_report=True, miktex_bin=None) -> dict:
    """Build figures + LaTeX (+ optional PDF) from an existing buoy curated run."""
    run_dir = Path(run_dir)
    manifest = json.loads((run_dir / "manifest.json").read_text())
    if manifest.get("reference") != "buoy":
        raise ValueError(f"not a buoy curated run: {manifest.get('reference')!r}")
    kept = [item for item in manifest["sources"] if item["curated_path"]]
    if not kept:
        raise ValueError("no curated file in the run: no report")
    with (run_dir / "recipe.toml").open("rb") as stream:
        recipe = tomllib.load(stream)
    empty = [_short_name(item["path"]) for item in manifest["sources"] if not item["curated_path"]]
    note = (f" {len(empty)} source catalogue(s) had no row left after the date selection and "
            "have no curated file: " + ", ".join(empty) + ".") if empty else ""
    manifest = {**manifest, "sources": kept}
    report_dir = run_dir / "report"
    assets_dir = report_dir / f"images_{DOCUMENT_STEM}"
    assets_dir.mkdir(parents=True, exist_ok=True)
    stage_latex_assets(ASSET_DIR / "latex", assets_dir)

    entries = _entries(kept)
    frame = read_coalign_frame(entries)
    figure_coverage(frame, assets_dir / "coverage.png", positions=True)
    figure_monthly(frame, assets_dir / "monthly.png")
    figure_distribution(frame, VALUE_COLUMN, "Buoy significant wave height", "m",
                        assets_dir / "distribution.png")
    final = pd.to_numeric(frame[VALUE_COLUMN], errors="coerce").to_numpy(dtype=float)
    both = figure_initial_vs_final(_initial_values(kept), final,
                                   assets_dir / "swh_initial_vs_final.png")
    finite = final[np.isfinite(final)]
    summary = ({"mean": float(finite.mean()), "median": float(np.median(finite))}
               if finite.size else {})
    tex = build_curated_report(
        title="Sentinel-1 Curated wave buoy dataset", platform="WV | BUOY",
        instrument="Sentinel-1 WV",
        reference="wave buoy CMEMS in situ wave", variable="significant wave height (m)",
        document_stem=DOCUMENT_STEM, recipe=recipe, manifest=manifest,
        figures={"coverage": assets_dir / "coverage.png", "monthly": assets_dir / "monthly.png",
                 "distribution": assets_dir / "distribution.png"},
        summary=summary, observation_path=run_dir / "manifest.json",
        field_descriptions=FIELD_DESCRIPTIONS, value_column=VALUE_COLUMN, product="BUOY",
        catalogue_text={"REF_PRODUCT": REFERENCE_TEXT},
        general_description=GENERAL_DESCRIPTION + note,
        coverage_extra=coalign_coverage_blocks(frame, assets_dir.name, assets_dir, positions=True),
        monthly_extra=coalign_monthly_blocks(frame, assets_dir.name, assets_dir),
        distribution_extra=(_figure_block(
            f"{assets_dir.name}/{both.name}",
            "Buoy significant wave height before and after the curation, in percent of the rows.",
            "fig:buoy_initial_vs_final") if both else ""))
    tex_path = report_dir / f"{DOCUMENT_STEM}.tex"
    tex_path.write_text(tex, encoding="utf-8")
    pdf_path = None
    if compile_report:
        pdf_path = compile_pdf(report_dir, DOCUMENT_STEM, miktex_bin)
        purge_latex_byproducts(report_dir, DOCUMENT_STEM)
        versioned = report_dir / f"{DOCUMENT_STEM}_{recipe['version']}.pdf"
        pdf_path.replace(versioned)
        pdf_path = versioned
    figures = {path.stem: str(path) for path in sorted(assets_dir.glob("*.png"))}
    manifest = json.loads((run_dir / "manifest.json").read_text())
    manifest.update({"report_tex": str(tex_path), "pdf": str(pdf_path) if pdf_path else None,
                     "figures": figures})
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return {"tex": str(tex_path), "pdf": str(pdf_path) if pdf_path else None,
            "figures": figures}
