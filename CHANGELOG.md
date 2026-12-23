# Changelog

The changes of each version that users can see: new features, changed output, and what to
change in your recipes or code (nothing, so far: earlier recipes, commands and imports keep
working). Earlier versions are described in the
[GitHub releases](https://github.com/umr-lops/soba_reference_repo/releases) (tags `v0.2.0`,
`v0.3.0`, `2026.9.26`, `2026.11.28`).

## Unreleased

### Added

- **RCM (RADARSAT Constellation Mission)**, as a draft outside the published SOBA specification
  (proposal in [docs/rcm_spec_draft.md](docs/rcm_spec_draft.md)):
  - `soba_build_coalign` builds RCM catalogues: `sar_mode` is a beam family (`"SC50M"`,
    `"SCLN"`, `"3M"`...), which is the mode of the file names, and `[archives] rcm` lists the
    roots that hold `rcm-1`, `rcm-2` and `rcm-3`. RCM rows have a `sar_beam` column; the OCN and
    SLC columns are empty.
  - `soba_curate_dataset` curates them (`mode` = a beam family, or `"RCM"` for all of them).
  - `soba_rcm_catalogue_report` writes the SWOT, altimeter and scatterometer documents, one per
    beam family, as `soba_iw_catalogue_report` does for Sentinel-1 IW.
  - `sar_missions` filters the satellites: `S1A`..`S1D` or `RCM1`..`RCM3`.
- **IW TEST and TARGET datasets**: `soba_create_test_dataset` with a `kind = "iw-test"` recipe
  restricts curated IW datasets to a list of GRD SAFEs and writes one TEST Parquet per variable
  (`swh`, `wind-speed`, `wind-direction`), with an HTML page each; see
  [examples/iw-test-0.2.toml](examples/iw-test-0.2.toml). `soba_create_target_dataset` makes
  their TARGET (`--html` adds a page per file).
- TEST and TARGET files that mix references have one set of columns per reference (`alti_*`,
  `swot_*`, `scat_*`, spec 1.9.0). `soba_validate_parquets --reference mixed` checks them, and is
  the default for IW files; several files can be given.
- `soba_rename_test_references` writes a new version of the WV TEST files 0.1 with the column
  names of spec 1.9.0; rows, values and order do not change.
- `soba_wv_catalogue_report`, the new name of `soba_catalogue_report`, beside
  `soba_iw_catalogue_report` and `soba_rcm_catalogue_report`.
- Two registries, `soba_reference_repo.missions` (one `Mission` per SAR mission) and
  `soba_reference_repo.references` (one `Reference` per curation `reference`). Each mission and
  each reference is declared once, and every stage reads it there, so adding one takes a few
  files (see the README, "Development").
- This changelog.

### Changed

- **Package layout**: one folder per stage, `coalign/`, `curation/`, `benchmark/`,
  `validation/` and `reports/`. The former module paths still work (imports, patch targets and
  `python -m`), so code written for earlier versions needs no change:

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

  `soba_reference_repo.curation` is now a package split into `naming`, `rules`, `recipe` and
  `writing`. It still exports every name of the former module, but a constant set on the
  package no longer changes what the code reads: set it on its submodule
  (`curation.writing.BATCH_ROWS`, not `curation.BATCH_ROWS`). `library_version` is in
  `soba_reference_repo.version`, and is still importable from `pdf_support`.
- **Recipes**: `satellites` is now `sar_missions`. `satellites` is still read, and the validated
  recipe holds both keys. A product named without its soba_matchups platform folder
  (`swot/d2` for `s1/swot/d2`) is still found, with a warning that gives the new name.
- **Generated documents** (text only; the datasets do not change):
  - the HSCAT TEST/TARGET report gives the command `soba_create_test_dataset --recipe
    recipe.toml`, as the SWOT one does, instead of `python -m
    soba_reference_repo.create_test_dataset ...`;
  - the footer of the HTML catalogue reports names the module that wrote them
    (`reports.grd_catalogue`, `reports.wv_catalogue`).
- The format checks follow spec 1.9.0 (was 1.7.0).
- The package description names Sentinel-1 and RCM.
- **Apptainer image** (`apptainer.def`): it installs pixi's `default` environment from
  `pixi.lock`, the versions CI tests. It now also finds the OCN / SLC twins of IW catalogues
  (`cdsodatacli`). `apptainer run <image> soba_<command> ...` runs any command of the package.
  Without a command name, it still runs `soba_create_test_dataset`. A `pip --user` copy in the
  mounted home is no longer imported.

### Fixed

- IW catalogues built without the `imerg` source have the mandatory `imerg_rainrate` column
  (empty), so they pass validation.
- Curated files made from C3S altimeter catalogues get the `source alti` global attribute.
- A damaged TenGeoP summary or a SAFE name with no start time stops the build with an error that
  names the file.
- The curated report of an RCM run reads its sources as RCM catalogue names (it stopped with "not a
  Sentinel-1 IW … catalogue name").
- Every file and document of a run records the same `library version`. Git is asked once per run
  and given 60 s instead of 5, so a slow file system no longer turns `commit …` into `version …`
  in some of the files.

### Development

- Development and CI use the pixi environments of `pyproject.toml`, pinned by `pixi.lock`:
  `pixi run test`, `pixi run lint`, `pixi run -e docs docs`, `pixi run -e build check-dist`.
  CI also runs the tests on Python 3.11, the oldest supported version.
- `pixi run lint` runs mypy after ruff; the package has no mypy errors.
- The package imports its own modules by name (`from soba_reference_repo.version import
  library_version`), and ruff rejects relative imports (`from .`, `from ..`, rule TID252).
- Tests check that the commands, the public names and the module paths of earlier versions are
  still there (`test_commands.py`, `test_main_api.py`, `test_former_paths.py`).
