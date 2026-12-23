Install and run
===============

Install the package in a Python 3.11+ environment::

   python -m pip install -e .

Create a reference pair
-----------------------

Copy ``examples/swot-curation.toml`` to a local recipe. Set ``reference = "swot"``,
point each ``[[catalogues]]`` path to a WV co-aligned Parquet, and choose a new
``output_dir``. Paths in the recipe are resolved relative to that file. Then run::

   soba_create_test_dataset --recipe path/to/recipe.toml

The recipe selects SWOT WV or HSCAT. ALTI is not supported. ``soba_reference_repo`` remains an alias for the same command. The recipe client module is ``soba_reference_repo.create_test_dataset``.

The recipe supports any nonempty subset of S1A through S1D. Dates use ``YYYYMMDD``
and versions use ``X.Y`` (see ``Curated filenames`` below for the bump rule).
The output directory must not already exist. The tool
saves one Curated Parquet per satellite and writes aligned TEST and TARGET Parquets.
It uses a temporary merge for pairing but does not persist a merged Curated file.
The run's ``report/`` directory holds the editable TeX and optional PDF. Figures,
``soba.sty`` and the logo live in ``images_<report-stem>/``; the TeX uses relative
paths to that folder. Upload the TeX and this folder together to PLMLatex.
Set ``compile = true`` to request a PDF if pdflatex or Tectonic is installed.

Each SWOT catalogue starts with 13 ordered quality filters. Change a default
filter under its catalogue with ``[[catalogues.rules]]`` and the default's ``id``;
set ``enabled = false`` to skip it. A new ``id`` with ``name`` and ``clauses``
appends a rule. Operators are ``eq``, ``gt``, ``ge``, ``lt``, ``le``, ``in``,
``present``, ``date_gt``, ``date_lt``, ``abs_diff_le``, ``angle_diff_le``,
``rel_diff_le``, ``not_in_window_for``, and ``imagette_circstd_le``. Date
operators parse values as UTC: ``date_gt`` keeps timestamps strictly after
midnight UTC on the given date, while ``date_lt`` keeps timestamps strictly
before that midnight. Missing or invalid timestamps do not match. Unsupported
references fail before output files are written.

``rel_diff_le`` keeps rows whose ``|col - ref|`` is at most a fraction of a
strictly positive ``ref`` (``NaN`` or non-positive references are rejected),
e.g. ``["ref_hs_alti_closest", "rel_diff_le", ["ww3_swh", 0.30]]``.
``not_in_window_for`` drops rows whose reference ``fname`` matches any of a
list of patterns while a time column (e.g. ``sar_time``) falls in the half-open
window ``[from, to)``; patterns identify the altimeter from the reference
filename, so one rule can cover both the CCI
``SEASTATE-L2P-SWH-<sat>-…`` and the CMEMS ``global_vavh_l3_rt_<token>_…``
names.

For HSCAT, copy ``examples/hscat-curation.toml`` and set each ``path`` and a new
``output_dir``. Choose one ``reference_variable`` per run: ``windspeed`` or
``winddirection``. Both use the sole built-in speed-difference rule,
``abs(ecmwf_wind_speed - ref_param_2) <= 2 m/s``. The example explicitly adds
circular ECMWF/HSCAT direction difference <= 30 degrees, zero ice probability,
``ref_flag == 0``, mission-specific dates, and final imagette consistency.
No rain filter is built in. Rows
with duplicate ``primary_key`` values after curation are excluded as a group from
both outputs; the manifest records those integrity exclusions separately from
Curated quality-filter counts. HSCAT and SWOT TEST/TARGET filenames share the compact pattern
``S1_reference_test_dataset_WV_<production-date>_<variable>_<version>.parquet`` and
``S1_target_dataset_WV_<production-date>_<variable>_<version>.parquet``. The report
TeX names are ``S1_curated_WV_SV_KNMI-HSCAT-HY2-25km.tex`` and
``S1_curated_WV_SWOT_PODAAC_D0.tex``. Their ``images_<report-stem>/`` folders
contain the three data figures, SOBA dataflow, style, and logo. Only the PDF gains
the recipe version suffix: ``<report-stem>_<version>.pdf``. Parquet naming is unchanged.

Reports use Curated rows for figures and counts. Table 4 lists the generated
observation file's exact columns and types; its TEST filename does not assign a
final split. Sequential quality-filter counts precede the before/after summary.
Product providers and the current SOBA reference appear in the public report;
commands and recipe details remain in the manifest. Source coverage, polarization,
and reference-product details remain traceable there.
Reference-distribution plots show each mission as a distinct step line, normalized
to percentages on shared bins, with sample counts in a centered legend.
Wind-direction bins span 0–360 degrees.

HSCAT coverage and rollback
----------------------------------------

The first HSCAT map (``sar_coverage.png``) separates Sentinel-1 missions and HY-2
platforms, with one shared logarithmic count scale and per-panel dates/counts.
Counts are Curated rows, not unique imagettes or observation rates. Invalid SAR
coordinates are omitted; unrecognized reference IDs appear as ``Unknown HY-2``.
SWOT and non-Curated TEST maps are unchanged.

Each HSCAT run also retains the previous global map as
``sar_coverage_global.png`` and an editable ``sar_coverage.svg``. Their paths are
recorded under ``coverage_alternatives`` in the manifest, outside the report's
figure list. To revert an existing report, change only the coverage figure path
to ``sar_coverage_global.png``, restore the global-map description/caption, and
recompile; no data rerun is needed. The pre-panel implementation is preserved in
Git at ``b05936e`` (``hscat_report.py`` and ``curated_report.py``).

Per-imagette HSCAT direction consistency
--------------------------------------------------

Add this optional rule last for each mission (it is already in the example)::

   [[catalogues.rules]]
   id = "imagette_direction_consistency"
   name = "Per-imagette catalogue direction circular STD <= 10 degrees"
   clauses = [["ref_param_1", "imagette_circstd_le", ["sar_safe_slc", 10]]]

Missing or blank imagette identities are excluded before grouping; the run logs
and manifest record their count separately. Malformed non-empty identities
raise an error with example values. This does not change the source catalogue.

Rule on a metric of a variable against a reference
--------------------------------------------------

``metric_abs_lt`` drops the groups of rows (for example a buoy in a year) whose bias, RMSE or any
other metric of a variable against a reference is too large. The metrics are not computed during
the curation: they come from a small Parquet table, one row per group, with the key columns, a
``count`` column and one column per metric. Declare the table in the recipe and name it in the
clause::

   [metric_tables.ww3]
   path = "buoy_year_swh_vs_ww3_0.1.parquet"      # relative to the recipe
   group_by = ["platform_id_buoy", "ref_time:year"]
   min_count = 30        # groups with fewer points are untested
   untested = "keep"     # or "drop": what happens to untested rows

   [[catalogues.rules]]
   id = "ww3_agreement"
   name = "Hs agrees with WW3"
   clauses = [["swh_buoy", "metric_abs_lt", ["ww3", "bias", 0.45]],
              ["swh_buoy", "metric_abs_lt", ["ww3", "rmse", 0.45]]]

``group_by`` lists catalogue columns; ``column:year`` is the year of a time column. The table
holds the same keys under the names ``platform_id_buoy`` and ``ref_time_year``. A row is kept when
the absolute value of the metric of its group is strictly below the threshold. Rows of a group
that is not in the table, or has fewer than ``min_count`` points, are untested. The manifest
records the table (path, sha256, settings and its Parquet attributes) and each step counts the
tested, rejected and untested rows. A rule that names an unknown table or metric stops the run
before any file is written. Only ``soba_curate_dataset`` loads ``[metric_tables]``.

Curated reports
---------------

SWOT and HSCAT write their Curated document (figures + LaTeX + optional PDF)
inside the run's ``report/`` directory when the recipe is run. The document stem
and figure set are fixed per reference (``S1_curated_WV_SWOT_PODAAC_D0`` and
``S1_curated_WV_SV_KNMI-HSCAT-HY2-25km``). All three share one LaTeX template,
so the layout, style and page structure are identical.

The altimeter curation (``reference = "altimeter"``, ``soba_curate_dataset``) is
curation-only by default. To also build its Curated document, set ``report = true``
(and ``compile = true`` for a PDF) in the recipe and re-run the same command, or
rebuild the report from an already-curated run directory without re-running the
curation::

   soba_curate_dataset --run-dir path/to/curated-run [--no-compile]

The altimeter report is a single document describing every Curated Parquet in the
run (CCI SeaState V5 and CMEMS ALTI-L3-VAVH). When a satellite has both a CCI and a
CMEMS catalogue, each gets its own labelled column (e.g. ``S1A CCI-SeaState`` and
``S1A CMEMS-VAVH``) rather than being collapsed by mission. The reference-distribution
figure uses ``ref_hs_alti_closest`` (the altimeter significant wave height).

PDF compilation uses ``pdflatex`` and falls back to ``tectonic`` automatically when
``pdflatex`` is absent or incomplete (e.g. a partial TeX Live install without its
format files). Either engine is sufficient.

Curated filenames
-----------------

Both SWOT and HSCAT use
``S1{A,B,C,D}_curated_<mode>_<startdate>_<stopdate>_<productiondate>_<polarization>_<refproductname>_<version>.parquet``.
Coverage dates, polarization, and reference product retain the source catalogue
values, including for empty Curated outputs; they are not recalculated after
filtering. Production date and version come from the recipe. Native data and
TEST/TARGET filenames are unchanged. Invalid source names fail before output creation.

The ``X.Y`` version follows a fixed convention:

- ``X`` (major) bumps when the curated **content** changes in a way visible to
  users, e.g. adding, removing or tightening curation rules so that different
  rows are kept or dropped.
- ``Y`` (minor) bumps only when the build script changes but the resulting
  Parquet content is unchanged.

Example: adding the ``alti_ww3_30pct``, ``cfosat_pre2024`` and
``hy2b_frozen_20230219`` rules to the v1.0 "no_rain" curation drops rows, so the
output is v2.0 (not v1.1).

Validate Parquets
-----------------

Validate one TEST, TARGET, or CHALLENGER file at a time::

   soba_validate_parquets --type test --file path/to/SWOT_TEST.parquet
   soba_validate_parquets --type target --file path/to/SWOT_TARGET.parquet
   soba_validate_parquets --type test --file path/to/SCAT_TEST.parquet --reference scat
   soba_validate_parquets --type target --file path/to/SCAT_TARGET.parquet --reference scat
   soba_validate_parquets --type challenger --file path/to/CHALLENGER.parquet

The default output shows the file path, row and column counts, and a ``[PASS]``
checklist after validation succeeds. Notes identify single-file limitations. Invalid
files produce an error without a success checklist.

TEST and TARGET checks cover their exported schemas, metadata, and individual keys.
CHALLENGER checks cover the ``primary_key`` and nullable float64 ``swh`` contract;
missing predictions are allowed, but non-null predictions must be finite. Single-file
validation does not establish alignment with another file or prove prediction coverage.
Each report includes a ``Schema checked:`` line with checked column names and
accepted types. These product validators require exact column names and order; the
exporter retains its internal TEST/TARGET alignment check after writing its outputs.

Both ``--type`` and ``--file`` are required. ``--reference`` defaults to ``swot``;
use ``--reference scat`` for SCAT TEST/TARGET files. A successful validation exits
0, invalid data exits 1, and invalid command arguments exit 2.

Create a CHALLENGER
-------------------

Copy ``examples/cci-seastate-challenger.toml``, set its paths and run
settings, then run::

   soba_produce_challenger --recipe path/to/challenger.toml

Use the run's ``audit.json`` to investigate missing predictions. Passing a
single-file CHALLENGER check does not establish a match to a particular TEST file.
