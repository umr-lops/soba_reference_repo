# soba_reference_repo

[![CI](https://github.com/umr-lops/soba_reference_repo/actions/workflows/ci.yml/badge.svg)](https://github.com/umr-lops/soba_reference_repo/actions/workflows/ci.yml)
[![Coverage](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/umr-lops/soba_reference_repo/badges/coverage.json)](https://github.com/umr-lops/soba_reference_repo/actions/workflows/ci.yml)
[![Tests](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/umr-lops/soba_reference_repo/badges/tests.json)](https://github.com/umr-lops/soba_reference_repo/actions/workflows/ci.yml)
[![Build](https://github.com/umr-lops/soba_reference_repo/actions/workflows/build.yml/badge.svg)](https://github.com/umr-lops/soba_reference_repo/actions/workflows/build.yml)
[![conda-forge build](https://github.com/conda-forge/soba_reference_repo-feedstock/actions/workflows/conda-build.yml/badge.svg)](https://github.com/conda-forge/soba_reference_repo-feedstock/actions/workflows/conda-build.yml)
[![Python](https://img.shields.io/badge/python-3.11-blue)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![pre-commit](https://img.shields.io/badge/pre--commit-enabled-brightgreen?logo=pre-commit)](https://github.com/pre-commit/pre-commit)
[![Docs](https://readthedocs.org/projects/soba-reference-repo/badge/?version=latest)](https://soba-reference-repo.readthedocs.io/en/latest/?badge=latest)

Recipe-driven production of the SOBA (SAR Ocean Benchmarks Analysis) reference datasets for
Sentinel-1 (and, as a draft outside the published specification, RCM), from the `soba_matchups`
STAC matchups to the files published for the benchmarks:

1. **co-aligned catalogues** (WV, IW and RCM): every matchup with its SAR metadata and ancillary
   data;
2. **curated datasets**: the catalogues filtered by recipe rules, with a report;
3. **TEST / TARGET datasets**: the benchmark pairs (SWOT, HSCAT) and their report;
4. **CHALLENGER** files: predictions to compare with a TEST dataset;
5. **validation** of every file against the
   [SOBA parquet format specification](https://soba.ifremer.fr/parquet_format_specification.html).

Recipes are TOML files; relative paths in them resolve against the recipe file. Runs never
overwrite an existing output. [CHANGELOG.md](CHANGELOG.md) lists the changes of each version.

## Contents

- [Install](#install)
- [Commands](#commands)
- [Co-aligned catalogues](#co-aligned-catalogues)
- [Curated datasets](#curated-datasets)
- [TEST and TARGET datasets](#test-and-target-datasets)
- [CHALLENGER](#challenger)
- [Validation](#validation)
- [Python modules](#python-modules)
- [Development](#development)

## Install

```bash
python -m pip install soba_reference_repo          # published package
conda install -c conda-forge soba_reference_repo   # once the first conda-forge build is out
pixi install                                       # development, from a checkout (see Development)
```

Optional extras: `.[challenger]` (netCDF4, for the CHALLENGER and the ancillary readers),
`.[iw]` (cdsodatacli, for the OCN / SLC twins of the IW catalogues).

## Commands

| Step | Command | Example recipe |
|---|---|---|
| Co-aligned catalogues (WV, IW, RCM) | `soba_build_coalign --recipe r.toml` | [coalign.toml](examples/coalign.toml), [coalign-iw.toml](examples/coalign-iw.toml) |
| WV catalogue report (PDF + HTML) | `soba_wv_catalogue_report --coalign dir \| --recipe r.toml \| --run-dir run [--html]` | – |
| IW catalogue report: SWOT, altimeters or scatterometers (PDF + HTML) | `soba_iw_catalogue_report dir_or_files... --output-dir d --version 0.1` | – |
| RCM catalogue report, the same documents (one per beam family) | `soba_rcm_catalogue_report dir_or_files... --output-dir d --version 0.1` | – |
| Curated datasets (WV altimeter) | `soba_curate_dataset --recipe r.toml \| --run-dir run [--html]` | [alti-curation.toml](examples/alti-curation.toml), [wv-alti-curation-v2.0.toml](examples/wv-alti-curation-v2.0.toml) |
| Curated datasets (IW and RCM: SWOT, altimeters, scatterometers) | `soba_curate_dataset --recipe r.toml \| --run-dir run` | [iw-alti-curation-1.0.toml](examples/iw-alti-curation-1.0.toml), [iw-swot-curation-1.0.toml](examples/iw-swot-curation-1.0.toml) |
| Curated datasets (WV wave buoys, SAR date rules) | `soba_curate_dataset --recipe r.toml` | [buoy-curation.toml](examples/buoy-curation.toml) |
| Curated + TEST / TARGET (SWOT, HSCAT) | `soba_create_test_dataset --recipe r.toml` | [swot-curation.toml](examples/swot-curation.toml), [hscat-curation.toml](examples/hscat-curation.toml) |
| TEST datasets (IW: swh, wind speed, wind direction) | `soba_create_test_dataset --recipe r.toml` | [iw-test-0.2.toml](examples/iw-test-0.2.toml) |
| TARGET from published TEST files | `soba_create_target_dataset --test-dir d --out-dir d` | – |
| Interactive HTML producer report | `soba_html_report --run-dir run` | – |
| CHALLENGER | `soba_produce_challenger --recipe r.toml` | [cci-seastate-challenger.toml](examples/cci-seastate-challenger.toml) |
| Validation | `soba_validate_parquets --type <type> --file f.parquet ...` | – |

The commands of earlier versions keep working: `soba_catalogue_report` is the former name of
`soba_wv_catalogue_report`, and `soba_reference_repo` remains an alias of
`soba_create_test_dataset`.

## Co-aligned catalogues

`soba_build_coalign` reads the `soba_matchups` day folders of one or more collections
(`products`, under `stac_root`: `s1/...` for Sentinel-1, `rcm/...` for RCM, e.g. `s1/alti/cci`) and
writes one Parquet per satellite, polarization and reference product, named
`S1X_coaligned_catalogue_<mode>_<start>_<stop>_<production>_<pol>_<product>_<X.Y>`.

- Both matchup layouts are read: the common one, `<collection>/<YYYY-MM-DD>/<product_type>/<mode>/`,
  and the older one where the day folder holds the run.
- Rows are streamed (memory does not grow with the period), sorted by SAR time; a repeated
  `primary_key` is kept once and counted in the file metadata; a failed run leaves no file.
- The catalogues need SAR **metadata only**: `sar_path_*` is the SAFE path when it is on disk,
  empty otherwise; the row is kept.
- `sar_lat` / `sar_lon` are not written (spec 1.5.0): the reference point locates the row.
- Recipes written before the RCM support still run unchanged. `satellites` is read as
  `sar_missions`. A product named without its platform folder (`products = ["swot/d2"]`) is read
  from `s1/swot/d2`, with a warning asking to write the new path. A product folder found nowhere
  gives a warning: it adds no row.

### WV (default, `sar_mode = "WV"`)

One row per reference point and WV imagette, from the OCN WV matchups (`<day>/ocn/wv`); the
`primary_key` is built on the SLC twin of the OCN SAFE, found in the archive
(`<SLC SAFE>:WV_<NNN>_<lon>_<lat>`). SWOT catalogues are named after the release of the matchups,
`PODAAC-SWOT-KARIN-L2-WINDWAVE-D0` / `-D2`.

### IW (`sar_mode = "IW"`)

One row per reference point and IW **GRD** scene, from the GRD matchups (`<day>/grd/iw`); the
`primary_key` is the GRD SAFE name + `ref_lon` + `ref_lat` (spec 1.5.0).

- The OCN and SLC twins of each GRD (one acquisition, slice times a second or so apart) come from
  the CDSE daily metadata Parquets through cdsodatacli (>= 2026.11.27, `find_products_in_parquet`:
  same platform, orbit, datatake and polarization, closest start within 8 s), when
  `sar_parquet_root` is set; otherwise their columns are empty.
- `[archives]` lists where SAFEs are looked for (`ocn`: the provider L2 tree; `l1`: MPC-layout
  roots, in order); a SAFE found nowhere gives an empty `sar_path_*`.
- SWOT parameters: `swh_swot`, `windspeed_swot` (`wind_speed_karin`), `windspeed_2_swot`
  (`wind_speed_karin_2`); `ref_flag` is `swh_karin_qual`; the other KaRIn flags, the distances
  to the footprint edges and `ref_distance_to_coast` (NASA GSFC grid) are kept.
- Altimeter parameters (`<day>/grd/iw` of the `alti/cci` and `alti/cmems` matchups):
  - ESA CCI Sea State v5 L2P (`CCI-SEA-STATE-ALTI-L2-V5`): `swh_alti` (`swh`), `ref_flag` =
    `swh_quality_level`, plus `swh_adjusted`, `swh_denoised`, `swh_uncertainty`,
    `swh_rejection_flags`, `sea_ice_fraction`;
  - CMEMS L3 (`CMEMS-WAV-L3-ALTI-TAC`): `swh_alti` (`VAVH`), no `ref_flag`, plus
    `VAVH_UNFILTERED`, `WIND_SPEED`.

  The extra columns depend on the reference product, so one build (recipe) takes one reference
  product (the SWOT releases together, or one altimeter product).
- File names carry the SWOT release (`-D0` / `-D2`) and the GRD polarization (`SV`, `SH`, `DV`,
  `DH`; a partial dual-polarization `VV` / `HH` product is filed under `SV` / `SH`).

### RCM (`sar_mode` = a beam family: `"SC50M"`, `"SCLN"`, `"3M"`...)

One row per reference point and RCM (RADARSAT Constellation Mission) **GRD** product, from
`<collection>/<YYYY-MM-DD>/grd/<beam>/` (one folder per beam, most of them empty). Same reference
products (SWOT, altimeters, scatterometers), columns and ancillary sources as IW, with `sar_beam`
added and no OCN / SLC twins (those columns stay empty).

- **Mode = beam family.** The `<mode>` of the file name is the family of the beam, as Sentinel-1
  has IW or WV: `SC50M`, `SCLN`, `SCSD`, `SC100M`, `SC30M` (ScanSAR), `16M`, `5M`, `3M` (strip-map
  style), `FSL`, `QP`, with an optional variant (`CP`, `HV`, `HIPRF`). Files are named
  `RCM<n>_coaligned_catalogue_<family>_...`; the beam itself is the `sar_beam` column.
  Only the polarizations `DH`, `DV`, `SH`, `SV` are produced (other combinations are counted as
  `skipped_polarization`).
- **`sar_mode` is the beam family**, so there is one recipe, folder and report per family, like
  one per mode for Sentinel-1. A build reads the beams of that family only
  (`spec.rcm_beam_patterns`: `SC50M` -> `sc50m?`, `16M` -> `16m[0-9]*`); the family is the mode of
  the file names and the `sar_mode` attribute. `sar_missions` restricts the satellites (`S1A`..`S1D`,
  `RCM1`..`RCM3`; `satellites` is its former name and still read). `[archives] rcm = [roots]` is
  where products are looked for (layout `rcm-<n>/<beam>/<year>/<doy>/<product>`).

  ```toml
  sar_mode = "SC50M"                   # the beam family
  stac_root = "/path/to/soba_matchups"
  output_dir = "."
  production_date = "20261221"
  version = "0.1"
  start = "2025-11-20"
  end = "2025-11-22"
  products = ["rcm/alti/cci"]          # one reference product per build
  # sar_missions = ["RCM1", "RCM3"]    # default: every satellite found
  [archives]
  rcm = ["/path/to/csa/satellite/l1/rcm"]
  ```
- **Reports.** `soba_rcm_catalogue_report <folders> --output-dir d --version 0.1` makes
  `RCM_catalogue_<family>_<SWOT_KARIN|ALTI|SCAT>_<version>.{pdf,html}`; given several families it
  writes one report per family in `d/<family>/`. The curated reports are built the same way (see
  "RCM curation").
- Suggested sample layout, one folder per mode and reference:
  `rcm/<family>/<reference>/*.parquet` (+ `recipe.toml`), `rcm/<family>/<ref>-catalogue-report/`,
  `rcm/<family>/alti-curated/run/`, next to `s1/iw/<reference>/` for Sentinel-1.
- This is **not** in the published SOBA specification yet: the proposal is
  [docs/rcm_spec_draft.md](docs/rcm_spec_draft.md), implemented in `spec.py` and checked by
  `soba_validate_parquets --type catalogue|curated` (reported as "RCM draft"). Curation and the
  reports handle the SWOT, altimeter and scatterometer references (see "RCM curation" below);
  challenger / test / target datasets do not handle RCM yet. The altimeter product
  `C3S-WAVE-L2P-INTERIM` is not in the spec's product list yet, so the validator fails it.

### Ancillary sources

Listed under `[ancillary]` (source = data root); a listed path must exist. A value that cannot be
read (no file, land, outside the grid) stays empty and is counted in the run summary. In IW
catalogues, the spec ancillary columns whose source is not given are written empty and listed in
the `ancillary columns not filled` global attribute.

| Key | Columns | Source | Rule | Modes |
|---|---|---|---|---|
| `tengeop` | `class_1`, `pos_1` | CLS TenGeoP SAR surface roughness classification | class of the WV imagette | WV |
| `ecmwf` | `ECMWF_Wind_Speed`, `ECMWF_Wind_Direction` | ECMWF operational forecast 10 m wind, 0.1°, hourly | nearest hour, nearest cell; direction "to" | WV, IW |
| `era5` | `ERA5_Wind_Speed`, `ERA5_Wind_Direction` | ERA5 reanalysis 10 m wind, 0.25°, hourly | nearest hour, nearest cell; direction "to" | WV, IW |
| `ww3` | `WW3_Hs`, `WW3_Tp` | WAVEWATCH III CCI sea state run GLOB-30M, 0.5°, hourly | nearest hour, nearest cell; `Tp = 1 / fp` | WV, IW |
| `gebco` | `bathymetry` | GEBCO grid, 15 arc-second | `-elevation` at the nearest cell (negative on land) | WV, IW |
| `seaice` | `sea_ice_concentration` | Bremen ASI v5.4 AMSR2, 6.25 km, daily | day and hemisphere file, nearest cell (fraction 0–1) | WV, IW |
| `imerg` | `imerg_rainrate` | IMERG Late V07B, 0.1°, half-hourly | half-hour file containing `ref_time`, nearest cell (mm/h) | WV, IW |

The WV catalogue report (`soba_wv_catalogue_report`) documents the raw catalogues with the
same figures and template as the curated reports.

## Curated datasets

### WV altimeter (`soba_curate_dataset`)

Copy [examples/alti-curation.toml](examples/alti-curation.toml) to `runs/`, update the
timestamped CCI / CMEMS catalogue paths and run settings, choose a new output directory, and run:

```bash
soba_curate_dataset --recipe runs/alti-recipe.toml
```

Keep one input per satellite and product (CCI and CMEMS may share a satellite). Only recipe
filters apply; the example keeps `imerg_rainrate == 0`. The outputs are one Curated Parquet per
input and a manifest (no TEST / TARGET).

For a fuller reference-quality screen (altimeter vs WW3 agreement, mission / date blackouts such
as CFOSAT pre-2024 or the HY2B 2023-02-19 frozen-value event), copy
[examples/wv-alti-curation-v2.0.toml](examples/wv-alti-curation-v2.0.toml). It uses two clause
types added for this use case:

```toml
# reject when |col - ref| exceeds `tolerance` *as a fraction* of `ref` (> 0)
clauses = [["ref_hs_alti_closest", "rel_diff_le", ["ww3_swh", 0.30]]]

# reject rows whose `fname` matches any reference-name pattern while the
# row time (e.g. `sar_time`) is in the half-open window [from, to)
clauses = [["fname", "not_in_window_for",
            ["sar_time", ["SEASTATE-L2P-SWH-CFOSAT-", "global_vavh_l3_rt_cfo_"],
             "2019-01-01", "2024-01-01"]]]
```

The `not_in_window_for` patterns match the reference filename that identifies the altimeter
(CCI `SEASTATE-L2P-SWH-<sat>-…` and CMEMS ALTI-L3-VAVH `global_vavh_l3_rt_<token>_…` names), so a
single rule covers both databases.

### WV wave buoys (`soba_curate_dataset`, `reference = "buoy"`)

Curates the `INSITU_CMEMS_WAVE_CERSAT` catalogues. No default rule applies: the recipe lists its
rules, for now the SAR date rules `sar_start` and `sar_end` (see
[buoy-curation.toml](examples/buoy-curation.toml)). Like the altimeter recipe, one mission may list
several catalogues (VV and HH). A catalogue with no row left gives no curated file and is listed
in `manifest.json`. With `report = true` the run also writes the PDF (`compile = true`) and, with
`--html`, the producer page; `soba_curate_dataset --run-dir run` rebuilds them.

### IW SWOT KaRIn and IW altimeters (`soba_curate_dataset`, `mode = "IW"`)

An IW recipe sets `mode = "IW"`, `reference = "swot"` or `"altimeter"`, and lists the IW
catalogues of `soba_build_coalign` (one per satellite, polarisation and SWOT release or altimeter
product: a mission may repeat). See
[examples/iw-alti-curation-1.0.toml](examples/iw-alti-curation-1.0.toml) and
[examples/iw-swot-curation-1.0.toml](examples/iw-swot-curation-1.0.toml) (the v1.0 rules: SAR
period per unit, GRD/SLC/OCN triplet, quality disclaimers, IW incidence band, more than 5 km from
the coast, no rain, no sea ice, reference quality and bad periods).

```bash
soba_curate_dataset --recipe runs/iw-alti-recipe.toml
```

- Catalogues are curated batch by batch (row-wise rules only), so tens of millions of rows fit
  in a few GB.
- A catalogue with no row left gives no curated file; the manifest lists it.
- With `report = true` the document is `report/S1_curated_IW_<SWOT_KARIN|ALTI>_<version>.{pdf,html}`
  (`iw_catalogue_report`, with a Curation section: rules, rows removed per rule, curated files).
  `soba_curate_dataset --run-dir run` rebuilds it.
- Clauses added for IW: `["sar_time", "date_gt", "2020-06-30T12:00:00"]` (a date and time) and
  `["sea_ice_concentration", "eq_or_missing", 0]` (missing or equal: the Bremen sea ice is missing
  outside the polar grids).

### RCM curation (`soba_curate_dataset`, `mode` = a beam family or `"RCM"`)

Same recipe as the IW ones with `mode` the beam family (`"SC50M"`: every catalogue must be of that
family) or `"RCM"` (catalogues of any family, one report each), missions `RCM1`..`RCM3`, and the RCM
catalogues
(`reference = "swot"`, `"altimeter"` or `"scat"`, including C3S wave L2P interim). The rules that
depend on Sentinel-1 (SAR period per unit, GRD / SLC / OCN triplet, quality disclaimers, IW
incidence band) do not apply; use `["sar_incidence_angle", "present"]` and
`["sar_angles_coarse", "eq", 0]` for the points the s1-geometry RCM model has no angle for.

- The report is one per beam family (the file name mode):
  `RCM_curated_<family>_<SWOT_KARIN|ALTI|SCAT>_<version>.{pdf,html}`, in `report/` when the run
  holds one family (the usual layout: one recipe and run per family, as Sentinel-1 has one per
  mode), in `report/<family>/` when it holds several.

### Curated report (PDF)

Set `report = true` in the recipe (and `compile = true` for a PDF) and re-run the same command,
or rebuild the report of an already-curated run without curating again:

```bash
soba_curate_dataset --run-dir path/to/curated-run [--no-compile]
```

The report is one document describing every Curated Parquet of the run; when a satellite has
both a CCI and a CMEMS catalogue, each gets its own labelled column. The reference-distribution
figure uses `ref_hs_alti_closest` (altimeter SWH). A PDF is compiled with `pdflatex`, falling
back to `tectonic`. The same shared template drives the SWOT and HSCAT Curated documents.
`--no-compile` also applies with `--recipe`. See [report details](docs/usage.rst).

### Interactive HTML producer report

The PDF is the dataset's business card; the HTML page is for the producers, to check that the
curation choices are relevant and that the columns hold what is expected. Add `--html` to
`soba_curate_dataset` or `soba_wv_catalogue_report` (or run `soba_html_report --run-dir
path/to/run`) to write `report/<document>_<version>.html`, rendered with Plotly.js (pinned CDN
build, so the page needs internet; only aggregates are embedded):

* sub-datasets (SAR unit x reference database x altimeter for WV-alti) with their row counts and
  time span;
* histogram, monthly counts and 2-degree density map of the reference variable (WV-alti
  `hs_alti_mean` then `ref_hs_alti_closest`, WV-SWOT KaRIn Hs, WV-HSCAT wind speed / direction),
  per sub-dataset;
* curated runs: the filter cascade replayed on the source catalogues (rows removed per rule and
  catalogue) and the same figures for the rows removed by any rule, compared with the kept rows;
* `--previous-run <run of version N-1>`: rules added / removed / changed and the row counts
  N-1 vs N;
* column conformity: type, missing fraction, range / distinct values and warnings (all missing,
  constant, latitude / longitude out of range, `UNKNOWN` strings).

### Versions

Curated filenames retain the source catalogue coverage dates, polarization and reference product;
the production date and the `X.Y` version come from the recipe:

- `X` (major) bumps when the curated **content** changes in a way visible to users, e.g. adding,
  removing or tightening curation rules so that different rows are kept or dropped;
- `Y` (minor) bumps only when the build script changes but the resulting Parquet content is
  unchanged.

Example: adding the `alti_ww3_30pct`, `cfosat_pre2024` and `hy2b_frozen_20230219` rules to the
v1.0 "no_rain" curation drops rows, so the output is v2.0 (not v1.1).

## TEST and TARGET datasets

`soba_create_test_dataset` curates SWOT or HSCAT WV catalogues and writes the TEST / TARGET pair
and its report; the recipe selects the reference.

### SWOT

1. Copy the example; keep your edited recipe in `runs/` so it stays out of Git:

   ```bash
   mkdir -p runs
   cp examples/swot-curation.toml runs/recipe.toml
   ```

2. Edit `runs/recipe.toml`: replace the S1A, S1C and S1D `path` values with your WV SWOT Parquet
   files. Check `production_date`, `version` and `output_dir` (it **must be new**). Set
   `compile = true` if you have `pdflatex` or Tectonic and want a PDF; otherwise the editable
   LaTeX report is written without compiling it.

3. Run:

   ```bash
   soba_create_test_dataset --recipe runs/recipe.toml
   ```

The example writes to `runs/swot-WV-20260930-0.1/`:

```text
recipe.toml                 Copy of the run settings
curated/                    One Curated Parquet per satellite
datasets/                   Paired TEST and TARGET Parquets
report/                     TeX, optional PDF, and images_<report-stem>/ assets
manifest.json               Source files, rules, counts, and output paths
```

Each satellite starts with 13 predefined SWOT filters. A `[[catalogues.rules]]` entry changes a
default filter when its `id` matches a default rule; a new `id` adds a filter after the defaults.
The example includes commented overrides and additions. Filters run in order: report counts read
`remaining / removed` after each filter. Curated counts can exceed TEST counts because the
exporter also checks required fields and duplicate keys. A satellite can contribute zero rows if
no input row passes its filters. Recipe rules support UTC `date_gt` and `date_lt` comparisons:
they select timestamps strictly later or earlier than midnight UTC on the stated date; invalid or
missing timestamps do not match.

Reports describe Curated observations, keep sequential filter counts, and document the generated
observation schema without assigning a final split. TeX and image-folder names stay versionless;
only PDFs carry the recipe version.

### HSCAT

Copy [examples/hscat-curation.toml](examples/hscat-curation.toml) to `runs/`, update the paths,
and choose `windspeed` or `winddirection` (the files are named `wind-speed` / `wind-direction`, as
in the spec). Wind-speed runs apply the ECMWF / HSCAT speed-difference filter; SCAT rule clauses
also support `abs_diff_le` for absolute differences between two columns. The example rejects
imagettes whose eligible SCAT matchup directions have a circular STD above 10°; keep this
configurable rule last. See [usage details](docs/usage.rst).

### TARGET only

`soba_create_target_dataset --test-dir <dir> --out-dir <dir> [--only PATTERN]` writes the TARGET
of already published TEST files: the SAR identifiers and the position and time of the reference,
without the reference value. The columns follow those of the TEST: `sar_safe_grd` in IW, one set
of `<ref>_lon`, `<ref>_lat`, `<ref>_time` per reference kind. `--html` adds a page per file.

`soba_rename_test_references --test-dir <dir> --out-dir <new dir> --version X.Y
--production-date YYYYMMDD` rewrites TEST files whose columns are named `ref_*` (WV 0.1) with the
names of the spec (`alti_*`, `swot_*`, `scat_*`); rows, values and order do not change.

### IW TEST datasets (`kind = "iw-test"`)

`soba_create_test_dataset` restricts the curated IW datasets to a list of GRD SAFEs (a CSV with
the columns `sar_safe_grd` and `tasks`: `wave`, `wind` or `wave,wind`) and writes one TEST Parquet
per variable: `swh` (altimeters and SWOT, task `wave`), `wind-speed` and `wind-direction`
(scatterometers, task `wind`). See [examples/iw-test-0.2.toml](examples/iw-test-0.2.toml).

- No other filter: the curation rules were applied upstream. The manifest counts the rows per
  source and lists the SAFEs without a row.
- The reference columns are named after the reference: `scat_lon`, `scat_windspeed`... The `swh`
  file mixes altimeters and SWOT: it has the `alti_*` and the `swot_*` columns, and a row fills
  only those of its own reference. `ref_product` gives the product.
- `primary_key` is unique: when two products share one (the same altimeter point in the CCI and
  CMEMS databases), the row of the first one in `inputs` is kept.
- `sar_path_*` are looked up again under `[archives]`; empty when the SAFE is not there.
- Each Parquet has an interactive page, `report/<name>.html`.

## CHALLENGER

Copy [examples/cci-seastate-challenger.toml](examples/cci-seastate-challenger.toml), set its paths
and run settings, then run:

```bash
soba_produce_challenger --recipe path/to/challenger.toml
```

The output follows the spec naming convention,
`S1_challenger_<challenger-name>_WV_<productiondate>_<version>.parquet`: `version` is `v1`, `v2`,
... (incremental) and `challenger_name` (optional, default `ESACCI-SEASTATE`) names the team or
model, without `_`. Each TEST row is matched at its reference point.

## Validation

### TEST, TARGET and CHALLENGER

One file at a time:

```bash
soba_validate_parquets --type test --file path/to/SWOT_TEST.parquet
soba_validate_parquets --type target --file path/to/SWOT_TARGET.parquet
soba_validate_parquets --type test --file path/to/SCAT_TEST.parquet --reference scat
soba_validate_parquets --type target --file path/to/SCAT_TARGET.parquet --reference scat
soba_validate_parquets --type challenger --file path/to/CHALLENGER.parquet
```

IW files, and WV files that mix references, have one set of columns per reference; several files
are accepted:

```bash
soba_validate_parquets --type test --file path/to/iw_test/*.parquet
soba_validate_parquets --type target --reference mixed --file path/to/wv_target/*.parquet
```

`--reference mixed` is the default for IW files (it checks the file name, columns, types, missing
values, that a row fills one reference only, primary keys, global attributes, and that a TARGET
holds no other column). For the others `--reference swot` is the default; use `--reference scat` for SCAT TEST / TARGET files. The report
shows the filename, row and column counts, a `[PASS]` checklist and a `Schema checked:` line with
the checked column names and accepted types; skipped checks and single-file limitations are named.
A failed validation reports the error without a success checklist. Single-file validation does not
check the alignment with another file (the exporter checks TEST / TARGET alignment before saving).

### Co-aligned catalogues and curated datasets

`--type catalogue` and `--type curated` check any reference (altimeter, SWOT, HSCAT / ASCAT) and
accept several files:

```bash
soba_validate_parquets --type catalogue --file /path/to/catalogue/s1-wv/*_2.0.parquet
soba_validate_parquets --type curated --file /path/to/curated/S1?/*_5.0.parquet
```

Each check is reported `[PASS]`, `[WARN]` or `[FAIL]`; the command exits 1 when any file has a
`[FAIL]`.

The checks follow the parquet format specification (`src/soba_reference_repo/spec.py`, spec
1.9.0); the last two rows are SOBA production checks outside the spec.

| Check | catalogue | curated |
|---|---|---|
| Filename convention (`S1X_<kind>_<mode>_<start>_<stop>_<production>_<pol>_<product>_<X.Y>`, dates `YYYYMMDD`) | FAIL | FAIL |
| `<product>` in the spec list (SWOT: `PODAAC-SWOT-KARIN-L2-WINDWAVE-<release>`) | FAIL | FAIL |
| Parquet readable, at least one row | FAIL | FAIL |
| Global attributes: `source <ref>`, `source ancillary datasets`, `library used to produce the parquet`, `library version`, `creation date`; curated: `source_catalogue_dataset` | FAIL | FAIL |
| Mandatory columns of the mode's spec table (WV; IW, also used for EW / SM); `ref_param` columns are named per dataset and not checked; `sar_lat`/`sar_lon` optional | FAIL | FAIL |
| `sar_time` non-null | FAIL | FAIL |
| Filename dates vs data | FAIL if data outside, WARN if name wider | FAIL unless first/last kept SAR dates |
| SAR positions (`\|sar_lat\| <= 90`, `-180 <= sar_lon <= 180`), only in older files that still have the optional `sar_lat`/`sar_lon` | WARN | FAIL |
| SAFE identities (missing / `UNKNOWN`) | WARN | WARN |
| Unit of the key SAFE (WV: SLC, IW: GRD) matches the filename unit | FAIL | FAIL |
| Primary keys non-null and unique | FAIL | FAIL |
| Primary key `ref_lon` / `ref_lat` with at least 2 decimals (every reference, SWOT included) | FAIL | FAIL |
| Curation provenance (`_curation_mission` = unit, `_curation_row` >= 0, unique); WARN when the columns are absent | – | FAIL |
| `dataset_version` / `production_date` metadata match the filename | – | FAIL (WARN if absent) |

## Python modules

The package has one folder per stage, and every command is a `main` function in it:

| Folder | Holds | Commands |
|---|---|---|
| `coalign/` | co-aligned catalogues: shared writer, WV, IW and RCM modes, ancillary readers | `soba_build_coalign` |
| `curation/` | recipe reader, rules, file names, writing; the command in `run.py` | `soba_curate_dataset` |
| `benchmark/` | TEST and TARGET (WV SWOT and HSCAT, IW), their column format (`product_format.py`), CHALLENGER | `soba_create_test_dataset`, `soba_create_target_dataset`, `soba_rename_test_references`, `soba_produce_challenger` |
| `validation/` | checks of TEST / TARGET / CHALLENGER (`benchmark.py`) and of catalogue / curated files (`catalogue.py`) | `soba_validate_parquets` |
| `reports/` | PDF and HTML documents, with the shared `latex.py` and `plotting.py` | `soba_wv_catalogue_report`, `soba_iw_catalogue_report`, `soba_rcm_catalogue_report`, `soba_html_report` |
| `missions/`, `references/` | one declaration per SAR mission and per curation reference (see [Development](#development)) | – |

`spec.py` (the SOBA parquet format), `positions.py` and `version.py` are shared by every stage.

Earlier versions had a flat layout. Its module paths still work: each former module is the
moved module itself, so imports, `unittest.mock.patch` targets and `python -m` keep working.
New code should use the new paths:

| Former module | Module |
|---|---|
| `soba_reference_repo.create_test_dataset` | `soba_reference_repo.benchmark.create_test` |
| `soba_reference_repo.create_target_dataset` | `soba_reference_repo.benchmark.create_target` |
| `soba_reference_repo.swot_test` | `soba_reference_repo.benchmark.swot` |
| `soba_reference_repo.hscat_test` | `soba_reference_repo.benchmark.hscat` |
| `soba_reference_repo.challenger` | `soba_reference_repo.benchmark.challenger` |
| `soba_reference_repo.iw_test` | `soba_reference_repo.benchmark.iw_test` |
| `soba_reference_repo.product_format` | `soba_reference_repo.benchmark.product_format` |
| `soba_reference_repo.rename_test_references` | `soba_reference_repo.benchmark.rename_test_references` |
| `soba_reference_repo.curate_dataset` | `soba_reference_repo.curation.run` |
| `soba_reference_repo.quality_disclaimers` | `soba_reference_repo.curation.quality_disclaimers` |
| `soba_reference_repo.validator` | `soba_reference_repo.validation.benchmark` |
| `soba_reference_repo.dataset_validator` | `soba_reference_repo.validation.catalogue` |
| `soba_reference_repo.catalogue_report` | `soba_reference_repo.reports.wv_catalogue` |
| `soba_reference_repo.iw_catalogue_report` | `soba_reference_repo.reports.grd_catalogue` |
| `soba_reference_repo.curated_report` | `soba_reference_repo.reports.curated` |
| `soba_reference_repo.alti_report` | `soba_reference_repo.reports.alti` |
| `soba_reference_repo.buoy_report` | `soba_reference_repo.reports.buoy` |
| `soba_reference_repo.hscat_report` | `soba_reference_repo.reports.hscat` |
| `soba_reference_repo.hscat_coverage` | `soba_reference_repo.reports.hscat_coverage` |
| `soba_reference_repo.html_report` | `soba_reference_repo.reports.html` |
| `soba_reference_repo.pdf_support` | `soba_reference_repo.reports.latex` |
| `soba_reference_repo.plotting` | `soba_reference_repo.reports.plotting` |

`soba_reference_repo.curation` was one module and is now a package. It still exports every name
of the former module, but its constants are read in the submodules: to change one, set it there
(`soba_reference_repo.curation.writing.BATCH_ROWS`, not `soba_reference_repo.curation.BATCH_ROWS`).

## Development

Development and CI use the [pixi](https://pixi.sh) environments of `pyproject.toml`
(`[tool.pixi.*]`), with the versions pinned in `pixi.lock`:

```bash
pixi install                      # once: the default environment (dev tools, netCDF4, cdsodatacli)
pixi run test                     # tests (add --cov=soba_reference_repo for the coverage)
pixi run -e py311 test            # the same on Python 3.11, the oldest supported one
pixi run lint                     # ruff, then mypy
pixi run precommit                # file checks and ruff (git add new files first)
pixi run -e docs docs             # Sphinx HTML in docs/_build/html (a warning is an error)
pixi run -e build check-dist      # wheel and sdist in dist/, the wheel tried in a clean venv
```

The package's commands run the same way: `pixi run soba_build_coalign --recipe recipe.toml`. The `pdf`
environment adds tectonic, so the report PDFs compile where there is no `pdflatex`
(`pixi run -e pdf soba_curate_dataset ...`). After changing `[tool.pixi.*]`, run `pixi install`
and commit `pixi.lock` with it: CI installs from the lock file and fails if it is out of date.

CI (GitHub Actions, through `prefix-dev/setup-pixi`) runs pre-commit, lint and the tests on every
push and pull request, the tests again on Python 3.11, and builds the docs and the distributions;
on `main` it also updates the coverage and test-count badges (`badges` branch, read by
shields.io). Releases are built with `pixi run -e build dist`. The SOBA report style and logo live
in `assets/latex/`.

Code layout: one folder per stage (see [Python modules](#python-modules)). The other top-level
modules (`swot_test.py`, `pdf_support.py`...) are the former paths of the moved modules: each one
replaces itself with the moved module, and `tests/test_former_paths.py` checks them. Add no code
to them. A module moved later keeps its former path the same way.

Code layout of the co-aligned catalogues: `coalign/catalogue.py` is shared by every mode
(streaming writer, file names, global attributes, ancillary sources); `coalign/wv.py` and
`coalign/iw.py` hold the mode-specific rows, columns and checks (`coalign/rcm.py`, RCM, is built on
the IW one: GRD only, one folder per beam); `coalign/ancillary/` one reader
per source; `rows.py` / `sar.py` / `stac.py` the shared value, SAR and matchup helpers.

Missions and references are declared once, in two registries that every step reads:

- `missions/` has one file per SAR mission (`sentinel1.py`, `rcm.py`). Each file holds the
  mission's satellites and modes, its `soba_matchups` folder, its report, its empty spec
  columns and its plot colors.
- `references/` has one file per curation `reference` (`swot`, `scat`, `altimeter`, `buoy`). Each
  file holds the reference's product-name prefixes, the `source <kind>` attribute and the report
  sections of its products.

To add a mission:

1. Write a `missions/` file.
2. Add a report module that declares the mission's `Platform` (as `reports/rcm_catalogue.py`
   does).
3. Add a `coalign` mode class.

Curation, validation, plots and the choice of report then follow from the registry.

To add a reference, write a `references/` file and add a report profile for it.

The older tables (`REFERENCE_KIND`, `ALTI_SECTIONS`, `MISSION_COLORS`...) keep their names and
values, so code written against `main` still runs. `tests/test_main_api.py` checks that every
public name of `main` still exists.

Licensed under [MIT](LICENSE).
