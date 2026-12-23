"""The mission and reference registries, and the former tables they replace (same values)."""

import re

import pytest

from soba_reference_repo import missions, references, spec


# ----------------------------------------------------------------------------- missions

@pytest.mark.parametrize("unit,name", [
    ("S1A", "S1"), ("S1D", "S1"), ("RCM1", "RCM"), ("RCM3", "RCM"), ("S1E", None), ("RCM4", None),
    ("rcm1", None), (None, None)])
def test_the_mission_of_a_satellite(unit, name):
    found = missions.of_unit(unit)
    assert (found.name if found else None) == name


@pytest.mark.parametrize("mode,name", [
    ("WV", "S1"), ("IW", "S1"), ("EW", "S1"), ("SM", "S1"), ("SC50M", "RCM"), ("SCLN", "RCM"),
    ("16MCP", "RCM"), ("3M", "RCM"), ("RCM", None), ("SC50MD", None), ("", None), (None, None)])
def test_the_mission_of_a_file_mode(mode, name):
    found = missions.of_mode(mode)
    assert (found.name if found else None) == name


def test_a_recipe_mode_can_name_every_mode_of_a_mission():
    assert missions.of_recipe_mode("RCM") is missions.RCM
    assert missions.of_recipe_mode("IW") is missions.SENTINEL1
    assert missions.of_recipe_mode("S1") is None
    assert missions.RCM.is_point_mode("RCM") and missions.RCM.is_point_mode("SC50M")
    assert missions.SENTINEL1.is_point_mode("IW") and not missions.SENTINEL1.is_point_mode("WV")


def test_no_satellite_or_mode_belongs_to_two_missions():
    samples = ["S1A", "S1B", "S1C", "S1D", "RCM1", "RCM2", "RCM3", "WV", "IW", "EW", "SM",
               "SC50M", "SC100M", "SCLN", "SCSD", "SC30MCP", "3M", "5MHV", "16M", "FSL", "QP"]
    for value in samples:
        owners = [m.name for m in missions.MISSIONS if m.is_unit(value) or m.is_mode(value)]
        assert len(owners) == 1, (value, owners)


def test_the_mission_of_a_file():
    assert missions.of_file("/x/RCM2_curated_SC50M_20251120_20251122_20261221_DH_P_0.1.parquet") \
        is missions.RCM
    assert missions.of_file("S1A_coaligned_catalogue_IW_x.parquet") is missions.SENTINEL1
    assert missions.of_file("notes.txt") is None
    assert missions.get("RCM") is missions.RCM
    with pytest.raises(KeyError, match="unknown mission"):
        missions.get("NISAR")


def test_the_registry_patterns_are_groups_of_every_mission():
    unit = re.compile(rf"_{missions.UNIT_RE.pattern}_")
    assert all(unit.fullmatch(f"_{u}_") for u in ("S1A", "RCM2"))
    assert not unit.fullmatch("_S1A") and not unit.fullmatch("_RCM_")
    mode = re.compile(rf"_{missions.MODE_RE.pattern}_")
    assert all(mode.fullmatch(f"_{m}_") for m in ("WV", "IW", "SC50M", "16MCP"))
    point = re.compile(rf"_{missions.POINT_MODE_RE.pattern}_")
    assert point.fullmatch("_IW_") and point.fullmatch("_SCLN_") and not point.fullmatch("_WV_")


@pytest.mark.parametrize("mission", missions.MISSIONS, ids=lambda m: m.name)
def test_each_mission_names_its_report_platform(mission):
    platform = mission.report_platform()
    assert platform.name == mission.name
    assert all(mission.is_unit(unit) for unit in mission.colors)


# ----------------------------------------------------------------------------- references

@pytest.mark.parametrize("product,kind", [
    ("KNMI-HSCAT-HY2-25km", "scat"), ("KNMI-ASCAT-METOP-5.7KM", "scat"),
    ("CMEMS-WAV-L3-ALTI-TAC", "alti"), ("CCI-SEA-STATE-ALTI-L2-V5", "alti"),
    ("C3S-WAVE-L2P-INTERIM", "alti"), ("PODAAC-SWOT-KARIN-L2-WINDWAVE-D2", "swot"),
    ("INSITU_CMEMS_WAVE_CERSAT", "buoy"), ("NOAA-NDBC-BUOYS-STDMET-TXT", None)])
def test_the_kind_of_a_reference_product(product, kind):
    assert references.kind_of_product(product) == kind


def test_every_spec_product_has_a_reference_but_the_noaa_buoys():
    """The NOAA buoys of the spec list have no catalogue builder yet (no reference owns them)."""
    orphans = [p for p in spec.REF_PRODUCTS if references.of_product(p) is None]
    assert orphans == ["NOAA-NDBC-BUOYS-STDMET-TXT", "NOAA-NDBC-BUOYS-CWIND-TXT"]


def test_the_sections_of_the_point_documents():
    reference, section = references.section_of("PODAAC-SWOT-KARIN-L2-WINDWAVE-D0")
    assert (reference, section) == (references.SWOT, "D0")
    assert references.section_of("KNMI-ASCAT-METOP-12.5km") == (
        references.SCATTEROMETER, "ASCAT-12.5km")
    assert references.section_of("PODAAC-SWOT-KARIN-L2-WINDWAVE-") is None
    assert references.section_of("INSITU_CMEMS_WAVE_CERSAT") is None


def test_curation_recipes_name_the_references():
    assert [r.name for r in references.REFERENCES] == ["swot", "scat", "altimeter", "buoy"]
    assert references.of_name("altimeter") is references.ALTIMETER
    assert references.of_kind("alti") is references.ALTIMETER
    assert references.of_name("alti") is None


# ----------------------------------------------------------------------------- former tables

def test_the_former_tables_keep_their_values():
    """Code written against main imports these names: the registries give them the same values."""
    from soba_reference_repo import curation
    from soba_reference_repo.reports import grd_catalogue as iw_catalogue_report
    from soba_reference_repo.reports import plotting
    from soba_reference_repo.coalign import catalogue, recipe

    assert set(catalogue.REFERENCE_KIND) == {
        ("KNMI", "scat"), ("INSITU_", "buoy"), ("CMEM", "alti"), ("CCI-", "alti"),
        ("C3S-", "alti"), ("SWOT", "swot"), ("PODA", "swot")}
    assert curation.REFERENCE_KIND.items() >= {
        "KNMI": "scat", "CMEM": "alti", "CCI-": "alti", "SWOT": "swot", "PODA": "swot",
        "INSI": "buoy"}.items()
    assert iw_catalogue_report.SWOT_PREFIX == "PODAAC-SWOT-KARIN-L2-WINDWAVE-"
    assert iw_catalogue_report.ALTI_SECTIONS == {
        "CCI-SEA-STATE-ALTI-L2-V5": "CCI", "CMEMS-WAV-L3-ALTI-TAC": "CMEMS",
        "C3S-WAVE-L2P-INTERIM": "C3S"}
    assert iw_catalogue_report.SCAT_SECTIONS == {
        "KNMI-HSCAT-HY2-25km": "HSCAT-25km", "KNMI-ASCAT-METOP-25KM": "ASCAT-25km",
        "KNMI-ASCAT-METOP-12.5km": "ASCAT-12.5km", "KNMI-ASCAT-METOP-5.7KM": "ASCAT-5.7km"}
    assert set(iw_catalogue_report.SCAT_TITLES) == set(iw_catalogue_report.SCAT_SECTIONS.values())
    assert plotting.MISSION_COLORS == {
        "S1A": "#0072B2", "S1B": "#E69F00", "S1C": "#009E73", "S1D": "#CC79A7",
        "RCM1": "#56B4E9", "RCM2": "#D55E00", "RCM3": "#F0E442"}
    assert recipe.SATELLITE.fullmatch("S1D") and not recipe.SATELLITE.fullmatch("RCM1")
    assert recipe.PLATFORM_FOLDER == {"S1": "s1", "RCM": "rcm"}


def test_a_curated_c3s_file_without_source_attribute_is_an_altimeter(tmp_path):
    """The curation table had no C3S entry ("source ref"); the registry has one table for all."""
    import pyarrow as pa

    from soba_reference_repo.curation import curated_global_attributes

    name = ("RCM1_coaligned_catalogue_SC50M_20251120_20251122_20261117_DH_"
            "C3S-WAVE-L2P-INTERIM_0.1.parquet")
    table = pa.table({"ref_source": ["c3s"]})
    attributes = curated_global_attributes(tmp_path / name, {}, table, "20261221")
    assert "source alti" in attributes and "source ref" not in attributes
