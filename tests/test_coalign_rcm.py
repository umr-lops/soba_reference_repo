"""RCM co-aligned catalogues from synthetic soba_matchups GRD days (one folder per beam)."""

import json
from datetime import datetime

import pyarrow.parquet as pq
import pytest

from soba_reference_repo.coalign import rcm
from soba_reference_repo.coalign.catalogue import build_catalogues
from soba_reference_repo.coalign.recipe import read_recipe, run_recipe
from soba_reference_repo.coalign.stac import find_beam_days

GRD = "RCM1_OK3308168_PK3519171_1_SC50MD_20250312_185003_HH_HV_GRD"
GRD_2 = "RCM3_OK3308168_PK3517294_1_SC50MD_20250312_015011_VV_VH_GRD"
GRD_3M = "RCM2_OK3308168_PK3518982_1_3M32_20250312_195244_HH_HV_GRD"
LABEL = "PODAAC_SWOT_KARIN_L2_WINDWAVE_D0"
PRODUCT = "PODAAC-SWOT-KARIN-L2-WINDWAVE-D0"


def point(lon, lat, **fields):
    base = {
        "ref_time_utc": "2025-03-12T18:30:08.210077952Z", "ref_lon": lon, "ref_lat": lat,
        "swh_karin": 2.5, "swh_karin_qual": 256, "swh_karin_uncert": 0.3,
        "wind_speed_karin": 9.2, "wind_speed_karin_qual": 268435712, "wind_speed_karin_2": 5.4,
        "wind_speed_karin_2_qual": 256, "dynamic_ice_flag": 0, "rain_flag": 0,
        "sar_distance_to_coast": 53.0, "sar_incidence_angle": 45.4, "sar_elevation_angle": 40.6,
        "sar_ground_heading": 348.0, "sar_ground_heading_uncertainty": None,
        "sar_distance_to_along_track_edge": 84778.3, "sar_distance_to_cross_track_edge": 7825.4,
        "sar_angles_coarse": False, "sar_angles_extrapolated": True,
        "delta_diff_time_minutes": -20.15,
    }
    base.update(fields)
    return base


def item(safe, points, platform="rcm-1", beam="SC50MD", polarization="HH+HV",
         start="2025-03-12T18:50:02.000000Z", product_type="GRD"):
    return {
        "type": "Feature",
        "properties": {
            "start_datetime": start,
            "sarmatchup:sar_instrument_mode": beam, "sarmatchup:sar_product_type": product_type,
            "sarmatchup:sar_platform": platform, "sarmatchup:sar_safe": safe,
            "sarmatchup:polarization": polarization,
            "sarmatchup:sar_orbit_direction": "ascending",
            "sarmatchup:matchups": [{
                "reference_file": "SWOT_L2_LR_SSH_WindWave_029_458_x_PGD0_02.nc",
                "reference_source": "SWOT KaRIn", "reference_version": "PGD0_02",
                "points": points,
            }],
        },
    }


def write_beam(collection, day, beam, items, label=LABEL, status="success"):
    run = collection / day / "grd" / beam
    (run / "items").mkdir(parents=True)
    (run / "manifest.json").write_text(json.dumps({"reference_product": label, "status": status}))
    for k, it in enumerate(items):
        (run / "items" / f"{k:03d}.json").write_text(json.dumps(it))
    return run


@pytest.fixture
def collection(tmp_path):
    root = tmp_path / "stac" / "swot" / "d0"
    write_beam(root, "2025-03-12", "sc50md", [
        item(GRD, [point(-21.86949, 73.91889), point(-21.9, 74.0, sar_incidence_angle=None)]),
        item(GRD, [point(1.0, 2.0)], polarization="HH+VV"),   # not a spec polarization
        item("RCM1_x_CH_CV_GRD", [point(1.0, 2.0)], polarization="CH+CV"),
    ])
    write_beam(root, "2025-03-12", "sc50ma", [
        item(GRD_2, [point(10.0, 20.0)], platform="rcm-3", beam="SC50MA", polarization="VV+VH",
             start="2025-03-12T01:50:11.000000Z")])
    write_beam(root, "2025-03-12", "3m32", [
        item(GRD_3M, [point(-5.0, 45.0)], platform="rcm-2", beam="3M32", polarization="HH")])
    write_beam(root, "2025-03-12", "sc30ma", [], status="no_matches")  # empty beam folder
    return root


def test_beam_family():
    assert [rcm.beam_family(b) for b in (
        "sc50md", "SC50MA", "sclna", "sc100mhva", "sc30mcpb", "scsda", "3m32", "16mcp9", "5m1",
        "fsl12", "qp22")] == ["SC50M", "SC50M", "SCLN", "SC100MHV", "SC30MCP", "SCSD", "3M",
                              "16MCP", "5M", "FSL", "QP"]


def test_polarization_and_satellite():
    assert [rcm.polarization_of(p) for p in (
        "HH+HV", "VV+VH", "HH", "VV", "HH+VV", "CH+CV", "HV", None)] == [
        "DH", "DV", "SH", "SV", None, None, None, None]
    assert rcm.satellite_of("rcm-2") == "RCM2"
    with pytest.raises(ValueError, match="unexpected RCM platform"):
        rcm.satellite_of("sentinel-1a")


def test_find_beam_days_filters_days_and_beams(collection):
    write_beam(collection, "2025-03-13", "sc50md", [])
    (collection / "2025-03-14.replaced-1" / "grd" / "sc50md").mkdir(parents=True)
    every = find_beam_days(collection, "2025-03-01", "2025-03-31")
    assert [(b, r.parent.parent.name) for b, r in every] == [
        ("3m32", "2025-03-12"), ("sc30ma", "2025-03-12"), ("sc50ma", "2025-03-12"),
        ("sc50md", "2025-03-12"), ("sc50md", "2025-03-13")]
    assert [b for b, _ in find_beam_days(collection, "2025-03-13", "2025-03-13")] == ["sc50md"]
    assert [b for b, _ in find_beam_days(collection, "2025-03-12", "2025-03-12",
                                         ["SC50M*"])] == ["sc50ma", "sc50md"]


def test_catalogue_files_rows_and_names(collection, tmp_path):
    archive = tmp_path / "csa" / "rcm-1" / "sc50md" / "2025" / "071" / GRD
    archive.mkdir(parents=True)
    paths, counts = build_catalogues(
        [collection], "2025-03-12", "2025-03-12", tmp_path / "out", "0.1",
        production="20261221", mode=rcm.RCM("SC50M", rcm.Archives([tmp_path / "csa"])))
    assert [p.name for p in paths] == [
        f"RCM1_coaligned_catalogue_SC50M_20250312_20250312_20261221_DH_{PRODUCT}_0.1.parquet",
        f"RCM3_coaligned_catalogue_SC50M_20250312_20250312_20261221_DV_{PRODUCT}_0.1.parquet",
    ]
    assert counts["rows"] == 3 and counts["skipped_polarization"] == 2
    assert counts["paths_found_grd"] == 1 and counts["beam_days"] == 2
    table = pq.read_table(paths[0])
    first = table.to_pylist()[0]
    assert first["primary_key"] == f"{GRD}_-21.8695_73.9189"
    assert first["sar_time"] == datetime(2025, 3, 12, 18, 50, 2)  # start_datetime, not the name
    assert first["ref_time"] == datetime(2025, 3, 12, 18, 30, 8)
    assert first["sar_safe_grd"] == GRD and first["sar_beam"] == "SC50MD"
    assert first["sar_path_grd"] == str(archive)
    assert first["sar_safe_ocn"] is first["sar_safe_slc"] is None
    assert first["sar_path_ocn"] is first["sar_path_slc"] is None
    assert first["sar_incidence_out_of_band"] is None
    assert first["sar_angles_extrapolated"] is True and first["sar_orbit_direction"] == "ascending"
    assert (first["swh_swot"], first["windspeed_swot"], first["ref_flag"]) == (2.5, 9.2, 256)
    assert table.to_pylist()[1]["sar_incidence_angle"] is None
    meta = {k.decode(): v.decode() for k, v in table.schema.metadata.items()}
    assert meta["sar_mode"] == "SC50M" and meta["ref_product"] == PRODUCT
    assert meta["satellite"] == "RCM1" and meta["rcm beams"] == "sc50m?"
    assert "not applicable" in meta["triplets"]
    other = pq.read_table(paths[1]).to_pylist()[0]
    assert other["sar_beam"] == "SC50MA" and other["sar_path_grd"] is None  # not on disk: kept


def test_a_build_reads_the_beams_of_one_family(tmp_path):
    root = tmp_path / "swot" / "d0"
    write_beam(root, "2025-03-12", "sc50md", [item(GRD, [point(1.0, 2.0)])])
    write_beam(root, "2025-03-12", "sc50mb", [item(GRD.replace("OK3308168", "OK1"),
                                                   [point(3.0, 4.0)], beam="SC50MB")])
    write_beam(root, "2025-03-12", "sclna", [item(GRD.replace("SC50MD", "SCLNA"),
                                                  [point(5.0, 6.0)], beam="SCLNA")])
    rows = {}
    for family in ("SC50M", "SCLN", "3M"):
        paths, counts = build_catalogues([root], "2025-03-12", "2025-03-12",
                                         tmp_path / f"out_{family}", production="20261221",
                                         mode=rcm.RCM(family))
        assert all(f"_{family}_" in p.name for p in paths)
        rows[family] = counts.get("rows", 0)
    assert rows == {"SC50M": 2, "SCLN": 1, "3M": 0}


def test_sar_missions_filter_and_the_beam_family_attribute(collection, tmp_path):
    paths, counts = build_catalogues(
        [collection], "2025-03-12", "2025-03-12", tmp_path / "out", production="20261221",
        mode=rcm.RCM("3M"), satellites=["RCM2"])
    assert [p.name.split("_")[0] for p in paths] == ["RCM2"] and counts["rows"] == 1
    meta = pq.read_schema(paths[0]).metadata
    assert meta[b"sar_mode"] == b"3M" and meta[b"rcm beams"] == b"3m[0-9]*"
    assert [p.name for p in build_catalogues(
        [collection], "2025-03-12", "2025-03-12", tmp_path / "out3", production="20261221",
        mode=rcm.RCM("3M"), satellites=["RCM3"])[0]] == []


@pytest.mark.parametrize("family", ["RCM", "IW", "sc50m", "SC50MX", ""])
def test_a_mode_must_be_a_beam_family(family):
    with pytest.raises(ValueError, match="not an RCM beam family"):
        rcm.RCM(family)


def test_unknown_reference_product_fails_loudly(collection, tmp_path):
    write_beam(collection, "2025-03-15", "sc50md", [item(GRD, [point(1.0, 2.0)])],
               label="KNMI_HSCAT_HY2A_25KM")
    with pytest.raises(ValueError, match="no IW catalogue mapping"):
        build_catalogues([collection], "2025-03-15", "2025-03-15", tmp_path / "out",
                         mode=rcm.RCM("SC50M"))


def test_one_build_takes_one_reference_kind(collection, tmp_path):
    write_beam(collection, "2025-03-16", "sc50md", [item(GRD, [point(1.0, 2.0)])],
               label="ESACCI_SEASTATE_L2P_V5")
    with pytest.raises(ValueError, match="one recipe per reference product"):
        build_catalogues([collection], "2025-03-12", "2025-03-16", tmp_path / "out",
                         mode=rcm.RCM("SC50M"))


RECIPE = """stac_root = "stac"
output_dir = "out"
production_date = "20261221"
version = "0.1"
start = "2025-03-12"
end = "2025-03-12"
products = ["swot/d0"]
"""


def test_rcm_recipe_through_the_coalign_entry_point(collection, tmp_path):
    recipe = tmp_path / "rcm.toml"
    recipe.write_text('sar_mode = "SC50M"\n' + RECIPE + 'sar_missions = ["RCM1", "RCM3"]\n'
                      '[archives]\nrcm = ["csa"]\n')
    paths, counts = run_recipe(recipe)
    assert [p.name.split("_")[0] for p in paths] == ["RCM1", "RCM3"]
    assert counts["rows"] == 3 and paths[0].parent == tmp_path / "out"


@pytest.mark.parametrize("text, message", [
    ('sar_mode = "SC50M"\nsar_parquet_root = "stac"\n', "unknown keys"),   # an IW key
    ('sar_mode = "IW"\n[archives]\nrcm = ["x"]\n', "archives takes"),      # IW: ocn / l1 roots
    ('sar_mode = "SC50M"\nbeams = ["sc50m*"]\n', "unknown keys"),          # family = the filter
    ('sar_mode = "RCM"\n', "RCM beam family"),                            # not a family
    ('sar_mode = "SC50M"\n[archives]\nl1 = ["x"]\n', "archives takes"),
    ('sar_mode = "SC50M"\nsar_missions = ["S1A"]\n', "RCM1..RCM3"),
])
def test_rcm_recipe_keys(tmp_path, text, message):
    recipe = tmp_path / "r.toml"
    recipe.write_text(text.split("\n[")[0] + "\n" + RECIPE
                      + ("[" + text.split("\n[", 1)[1] if "\n[" in text else ""))
    with pytest.raises(ValueError, match=message):
        read_recipe(recipe)


@pytest.mark.parametrize("label, product", [
    ("ESACCI_SEASTATE_L2P_V5", "CCI-SEA-STATE-ALTI-L2-V5"),
    ("KNMI_HSCAT_HY2B_25KM", "KNMI-HSCAT-HY2-25km"),
    ("KNMI_ASCAT_METOPC_12P5KM", "KNMI-ASCAT-METOP-12.5km"),
])
def test_altimeter_and_scatterometer_references(tmp_path, label, product):
    root = tmp_path / "ref"
    fields = {"swh": 2.0, "swh_quality_level": 3, "swh_adjusted": 2.1, "swh_denoised": 2.2,
              "swh_uncertainty": 0.1, "swh_rejection_flags": 0, "sea_ice_fraction": 0.0,
              "wind_speed": 7.0, "wind_direction_to": 100.0, "quality_flag": 0,
              "ice_probability": 0}
    write_beam(root, "2025-03-12", "sc50md", [item(GRD, [point(1.0, 2.0, **fields)])],
               label=label)
    paths, _ = build_catalogues([root], "2025-03-12", "2025-03-12", tmp_path / "out",
                                production="20261221", mode=rcm.RCM("SC50M"))
    assert paths[0].name.endswith(f"_DH_{product}_0.1.parquet")
    assert pq.read_table(paths[0]).num_rows == 1
