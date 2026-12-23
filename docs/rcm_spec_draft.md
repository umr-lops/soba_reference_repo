# RCM in the SOBA parquet format specification (draft for 1.10.0)

Proposal to add the RADARSAT Constellation Mission (RCM, GRD products) to the *Format description
for reference parquet datasets* (published: 1.9.0, 2026-12-23). It describes what
`soba_reference_repo` writes and validates today (`spec.py`, `validation/catalogue.py`);
nothing here is in the published document yet. Choices already taken by the SOBA producers are marked
**decided**; the naming as a whole still needs the specification owner's approval.

## 1. Naming convention (sections 1.1 and 1.2)

```
RCM{1,2,3}_coaligned_catalogue_<sarmode>_<startdate>_<stopdate>_<productiondate>_<polarization>_<refproductname>_<version>.parquet
RCM{1,2,3}_curated_<sarmode>_<startdate>_<stopdate>_<productiondate>_<polarization>_<refproductname>_<version>.parquet
```

- **Mission.** `S1{A,B,C,D}` becomes `S1{A,B,C,D}` or `RCM{1,2,3}` (RCM-1, RCM-2, RCM-3).
- **`<sarmode>`.** For RCM it is the **family** of the beam mnemonic, in upper case: the beam
  without its variant letter (ScanSAR) or its beam number (the other modes). RCM has 200+ beams,
  so a file per beam is not practical; the exact beam is the column `sar_beam`.

  | Beam examples | `<sarmode>` |
  |---|---|
  | `sc50ma` ... `sc50me` | `SC50M` |
  | `sc50mcpa`, `sc50mcpb`; `sc50mhva`; `sc50mhiprfa`; `sc50mhiprfcpb` | `SC50MCP`; `SC50MHV`; `SC50MHIPRF`; `SC50MHIPRFCP` |
  | `sc30ma` ... `sc30md`; `sc30mcpa` ...; `sc30mhvb` | `SC30M`; `SC30MCP`; `SC30MHV` |
  | `sc100ma`; `sc100mcpa`; `sc100mhva` ... `sc100mhvd` | `SC100M`; `SC100MCP`; `SC100MHV` |
  | `sclna` ... `sclnd`; `sclncpb` ... | `SCLN`; `SCLNCP` |
  | `scsda` | `SCSD` |
  | `3m1` ... `3m32`; `3mcp5`; `3mhv2` | `3M`; `3MCP`; `3MHV` |
  | `5m12`; `5mcp1`; `5mhv23` | `5M`; `5MCP`; `5MHV` |
  | `16m9`; `16mcp10`; `16mhv3` | `16M`; `16MCP`; `16MHV` |
  | `fsl12`; `fslcp3`; `qp22` | `FSL`; `FSLCP`; `QP` |

  Rule (`spec.rcm_beam_family`): remove the trailing digits (beam number), then, for a ScanSAR
  beam (`sc...`), its last letter (variant). Valid families are those of the pattern
  `spec.RCM_SAR_MODE_RE`: `(<n>M | FSL | QP)[CP|HV]` for the fine, spotlight and quad-pol beams,
  `SC(<n>M | LN | SD)[CP | HV | HIPRF | HIPRFCP]` for ScanSAR. It was checked against the 211 beam
  folders found in a sample of 592 days of the RCM matchups.
- **`<polarization>`.** Same four values. RCM dual-polarization GRD products: `HH+HV` -> `DH`,
  `VV+VH` -> `DV`; single: `HH` -> `SH`, `VV` -> `SV`. Other combinations (`HH+VV`, compact
  polarimetry `CH+CV`, `HV` alone) have no code and are **not produced** (decided: the four
  existing codes only; such products are counted as `skipped_polarization` by the builder).
- **`<refproductname>`, `<version>`.** Unchanged.

## 2. Content (new section "RCM parquet content")

The table of the **IW co-aligned catalogue** (section 2.1) applies: a row is one reference point
matched with one GRD product (whole product, no tile). The differences:

| Variable | Status | Content for RCM |
|---|---|---|
| `primary_key` | mandatory | `sar_safe_grd` + `ref_lon` + `ref_lat` (at least 2 decimals); RCM product names have no `.SAFE` suffix, e.g. `RCM1_OK3308168_PK3519171_1_SC50MD_20250312_185003_HH_HV_GRD_-21.87_73.92` |
| `sar_time` | mandatory | acquisition start of the product (the product name carries a time rounded up to 1 s) |
| `sar_beam` | **mandatory, new** | beam mnemonic of the product, upper case, e.g. `SC50MD`; its family is the file `<sarmode>` |
| `sar_safe_grd`, `sar_path_grd` | mandatory | RCM GRD product name; full path in the archive, empty when the product is not on disk (archive layout `rcm-<n>/<beam>/<year>/<doy>/<product>`) |
| `sar_path_ocn`, `sar_path_slc`, `sar_safe_ocn`, `sar_safe_slc` | mandatory | **always empty (null)**: RCM has no OCN or SLC product. The columns stay so that IW and RCM tables have one schema (decided) |
| `sar_incidence_angle`, `sar_elevation_angle`, `sar_ground_heading`, edge distances | mandatory | as in IW, estimated at the reference point |
| all other IW variables | as in IW | |

Curated datasets keep the columns of the catalogue (section 2.2); `source_catalogue_dataset` names
the `RCM*_coaligned_catalogue_...` file.

Not in this proposal: challenger, test and target datasets for RCM (their names have no mission
field, so only `<sarmode>` is affected); the NDBC/TAO buoy reference product.

## 3. Global attributes (section 4)

Unchanged. `sar_mode` and `satellite` are recorded as extra attributes by `soba_reference_repo`.

## 4. Document history line

| 1.10.0 | (date) | RCM missions (`RCM1`..`RCM3`) and beam families as `<sarmode>`; `sar_beam`; GRD-only RCM table | |

## 5. What the validator checks (`soba_validate_parquets --type catalogue|curated`)

- file name: `RCMn` goes with a beam family, `S1X` with WV / IW / EW / SM, never crossed;
- mandatory columns: the IW ones plus `sar_beam`;
- `sar_beam` is present and its family equals the `<sarmode>` of the file name;
- `sar_path_ocn`, `sar_path_slc`, `sar_safe_ocn`, `sar_safe_slc` are empty (FAIL otherwise);
- the unit (`RCMn`) of `sar_safe_grd` and of the curation provenance matches the file name;
- every existing check (keys, dates, key precision, global attributes) applies unchanged.

The reports say `spec 1.9.0 + RCM draft` for RCM files so that nobody mistakes the draft for the
published specification.
