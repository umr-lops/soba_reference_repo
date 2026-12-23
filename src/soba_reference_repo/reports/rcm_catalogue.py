"""PDF + HTML description of the RCM co-aligned catalogues or curated datasets (SWOT, altimeters,
scatterometers): ``soba_rcm_catalogue_report``.

The RCM catalogues (``coalign/rcm.py``) have the rows of the IW ones with an RCM GRD product
instead of an IW one, so the documents are those of ``grd_catalogue``: this module only
describes the RCM side, as a ``Platform`` (file names, words, and what changes in each reference
profile), and hands it to the functions of ``grd_catalogue``.

As Sentinel-1 has one document per mode, RCM has one per beam family (the ``<mode>`` of the file
names): ``RCM_catalogue_<family>_ALTI_<version>``, ``RCM_curated_<family>_ALTI_<version>``...
``build_reports`` writes them, in a ``<family>`` subfolder when several families are reported
together. The naming is a draft of the SOBA parquet specification (``spec``).
"""

from __future__ import annotations

import re

from soba_reference_repo.reports import grd_catalogue as iw
from soba_reference_repo import spec

# RCM<n>_<kind>_<beam family>_<start>_<end>_<production>_<pol>_<ref>_<X.Y>.parquet
NAME_RE = re.compile(
    r"^(?P<sat>" + spec.RCM_MISSION_RE.pattern + r")_(?P<kind>coaligned_catalogue|curated)_"
    r"(?P<mode>" + spec.RCM_SAR_MODE_RE.pattern + r")_"
    r"(?P<start>\d{8})_(?P<end>\d{8})_(?P<prod>\d{8})_"
    r"(?P<pol>[A-Z]{2})_(?P<ref>[A-Za-z0-9.-]+?)_(?P<version>\d+\.\d+)\.parquet$")

SAR_PRODUCTION = [
    "SAR geometry: incidence, elevation and heading at each point from the RCM model of "
    "s1-geometry (a per-beam profile across the swath calibrated on the L1 annotations, valid up "
    "to 57 degrees of latitude), with an empirical uncertainty. Points inside the catalogue "
    "footprint but outside the model footprint have no angle (null).",
    "Rows: built from the RCM GRD matchups (one folder per beam mnemonic; primary key on the GRD "
    "product name). The metadata come from the EODMS daily Parquet files; no product is opened. "
    "RCM has no OCN or SLC product, so those columns are always empty. sar_path_grd is filled "
    "only when the product is on the Ifremer archive.",
    "Ancillary fields: ECMWF operational and ERA5 10 m winds, WAVEWATCH III CCI GLOB-30M sea "
    "state, GEBCO 2019 bathymetry, Bremen ASI AMSR2 sea ice, GPM IMERG rain rate, NASA GSFC "
    "distance to coast.",
    "Files: one per satellite (RCM1 to RCM3), beam family (SC50M, SCLN, ...: the file name "
    "mode, the beam itself is sar_beam) and polarization (DH, DV, SH, SV; other combinations "
    "are not produced). The naming is a draft of the SOBA parquet specification.",
    "Library: umr-lops/soba_reference_repo (coalign RCM recipe, soba_build_coalign).",
]
COLUMNS = {  # the SAR side of an RCM row, the same for every reference
    "_curation_mission": "Curated files: RCM satellite of the source catalogue.",
    "primary_key": "GRD product name + reference longitude + latitude (4 decimals): row "
                   "identifier.",
    "sar_time": "Start time of the RCM acquisition (UTC).",
    "sar_incidence_angle": "SAR incidence angle at the reference point (deg, "
                           "s1-geometry RCM model); null outside its footprint.",
    "sar_elevation_angle": "SAR elevation (look) angle at the reference point (deg, "
                           "s1-geometry RCM model); null outside its footprint.",
    "sar_ground_heading": "SAR ground track heading at the reference point (deg from "
                          "north); null outside the model footprint.",
    "sar_ground_heading_uncertainty": "Ground heading uncertainty (deg); null beyond 57 "
                                      "degrees of latitude.",
    "sar_incidence_angle_uncertainty": "Incidence angle uncertainty (deg, leave-one-"
                                       "product-out RMSE of the beam profile).",
    "sar_elevation_angle_uncertainty": "Elevation angle uncertainty (deg, leave-one-"
                                       "product-out RMSE of the beam profile).",
    "sar_path_ocn": "Always empty: RCM has no OCN product.",
    "sar_path_slc": "Always empty: RCM has no SLC product.",
    "sar_path_grd": "Path of the RCM product on the Ifremer archive; null when not on "
                    "disk.",
    "sar_safe_grd": "RCM GRD product name (no .SAFE suffix).",
    "sar_safe_slc": "Always empty: RCM has no SLC product.",
    "sar_safe_ocn": "Always empty: RCM has no OCN product.",
    "sar_incidence_out_of_band": "Always empty for RCM (the IW swath band does not "
                                 "apply).",
    "sar_orbit_direction": "RCM orbit direction (ascending / descending), from the "
                           "EODMS catalogue.",
    "sar_beam": "RCM beam mnemonic of the product (e.g. SC50MD); its family is the "
                "file name mode.",
    "sar_angles_extrapolated": "True when the point is more than 10 degrees of "
                               "latitude outside the calibration data of the beam "
                               "profile.",
}
DROP_FLAGS = ("ocn_twin", "slc_twin", "triplet", "ocn_on_disk", "slc_on_disk",
                   "incidence_out_of_band")
PROFILES = {  # per reference family: what RCM changes in grd_catalogue.PROFILES
    "swot": {
        "stem": "RCM_catalogue_{mode}_SWOT_KARIN",
        "short": "SWOT",
        "scope": "RCM GRD scenes (beams of the {mode} family) co-located with SWOT KaRIn L2 LR "
                 "WindWave 2 km cells, enriched with model and satellite ancillary fields.",
        "production": [
            "Matchups: umr-lops/soba_matchups (STAC items, schema 25), one item per RCM GRD "
            "product and SWOT product; every KaRIn 2 km cell inside the SAR footprint within "
            "60 min is kept. Runs per SWOT release (D0 = PGD0/PID0, D2 = PGD2/PID2, PG "
            "preferred over PI for a given cycle and pass).",
            *SAR_PRODUCTION,
        ],
        "drop_flags": DROP_FLAGS,
        "columns": COLUMNS,
    },
    "alti": {
        "stem": "RCM_catalogue_{mode}_ALTI",
        "short": "ALTI",
        "title": "altimeters (ESA CCI Sea State v5, CMEMS L3, C3S)",
        "title_tex": "altimeters (ESA CCI Sea State v5, CMEMS L3, C3S)",
        "scope": "RCM GRD scenes (beams of the {mode} family) co-located with 1 Hz altimeter "
                 "significant wave heights (ESA CCI Sea State v5 L2P, CMEMS L3 NRT and C3S wave "
                 "L2P interim, all missions), enriched with model and satellite ancillary "
                 "fields.",
        "production": [
            "Matchups: umr-lops/soba_matchups (STAC items, schema 25), one item per RCM GRD "
            "product and altimeter file; every 1 Hz point inside the SAR footprint within 30 min "
            "is kept. Runs per reference product: ESA CCI Sea State v5 L2P, CMEMS "
            "WAVE_GLO_PHY_SWH_L3_NRT_014_001 and C3S wave L2P interim.",
            *SAR_PRODUCTION,
        ],
        "drop_flags": DROP_FLAGS,
        "columns": COLUMNS,
    },
    "scat": {
        "stem": "RCM_catalogue_{mode}_SCAT",
        "short": "SCAT",
        "scope": "RCM GRD scenes (beams of the {mode} family) co-located with KNMI L2B "
                 "scatterometer wind vector cells (HSCAT on HY-2B/C, ASCAT on MetOp-B/C), "
                 "enriched with model and satellite ancillary fields.",
        "production": [
            "Matchups: umr-lops/soba_matchups (STAC items, schema 25), one item per RCM GRD "
            "product and KNMI L2B orbit file; every wind vector cell inside the SAR footprint "
            "within 30 min is kept, quality and ice flags recorded, never filtered. Runs per "
            "reference product: HSCAT HY-2B/C/D 25 km, ASCAT MetOp-A/B 25 and 12.5 km, MetOp-B "
            "5.7 km and MetOp-C 12.5 km.",
            *SAR_PRODUCTION,
        ],
        "drop_flags": DROP_FLAGS,
        "columns": COLUMNS,
    },
}


RCM = iw.Platform(name="RCM", name_re=NAME_RE, title="RCM {mode}", scene="RCM GRD",
                  unit="RCM satellite", recipe="RCM", incidence_band=False, profiles=PROFILES,
                  json_prefix="rcm")


def describe_file(path) -> dict:
    """File-name fields of an RCM catalogue, with its ``family`` and ``section``."""
    return iw.describe_file(path, RCM)


def has_report(reference: str) -> bool:
    """Whether the RCM catalogues of a curation ``reference`` (``altimeter``...) have a report."""
    return iw.has_report(reference, RCM)


def profile_of(family: str, mode: str) -> dict:
    """The profile of the RCM documents of one reference family and beam family."""
    return iw.profile_of(family, RCM, mode)


def collect(paths) -> dict:
    """Aggregates of RCM catalogues of one beam family (``grd_catalogue.collect``)."""
    return iw.collect(paths, RCM)


def build_report(paths, output_dir, **kwargs) -> dict:
    """The document of RCM files of one beam family (``grd_catalogue.build_report``)."""
    return iw.build_report(paths, output_dir, platform=RCM, **kwargs)


def build_reports(paths, output_dir, **kwargs) -> list:
    """One document per beam family (``grd_catalogue.build_reports``)."""
    return iw.build_reports(paths, output_dir, platform=RCM, **kwargs)


def main(argv=None) -> int:
    return iw.cli(argv, platform=RCM, prog="soba_rcm_catalogue_report",
                  description=__doc__.splitlines()[0])


if __name__ == "__main__":
    raise SystemExit(main())
