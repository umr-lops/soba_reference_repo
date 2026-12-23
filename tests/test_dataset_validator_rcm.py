"""The RCM draft of the specification (spec.py): file names, columns, beams, GRD-only SAFEs."""

import pytest
from test_coalign_rcm import GRD, item, point, write_beam
from test_dataset_validator import GLOBAL_META, iw_frame, save, statuses

from soba_reference_repo import spec
from soba_reference_repo.coalign import rcm
from soba_reference_repo.coalign.catalogue import build_catalogues
from soba_reference_repo.validation.catalogue import validate_dataset

PRODUCT = "PODAAC-SWOT-KARIN-L2-WINDWAVE-D0"
NAME = f"RCM1_coaligned_catalogue_SC50M_20241126_20250630_20261117_DH_{PRODUCT}_0.1.parquet"
META = {**GLOBAL_META, "source alti": None, "source swot": "SWOT KaRIn"}


def rcm_frame(n=3, unit="RCM1", beam="SC50MD"):
    frame = iw_frame(n, unit="S1A")
    safes = [f"{unit}_OK{i}_PK{i}_1_{beam}_2025010{i}_000000_HH_HV_GRD" for i in range(n)]
    return frame.assign(
        primary_key=[f"{safe}_1.25_-10.50" for safe in safes], sar_safe_grd=safes,
        sar_safe_slc=None, sar_safe_ocn=None, sar_path_slc=None, sar_path_ocn=None,
        sar_beam=beam)


def test_valid_rcm_catalogue_passes(tmp_path):
    report = validate_dataset(save(tmp_path, rcm_frame(), NAME, metadata=META), "catalogue")
    assert report.ok, report.checks
    detail = dict((n, d) for _, n, d in report.checks)
    assert "RCM draft" in detail["Required columns"]
    assert "SC50M columns" in detail["Required columns"]
    assert statuses(report)["SAFE identities"] == "PASS"
    assert statuses(report)["SAFE unit matches the filename"] == "PASS"
    assert statuses(report)["Beam matches the filename mode"] == "PASS"


def test_rcm_catalogue_written_by_the_builder_validates(tmp_path):
    root = tmp_path / "swot" / "d0"
    write_beam(root, "2025-03-12", "sc50md", [item(GRD, [point(-21.86949, 73.91889)])])
    paths, _ = build_catalogues([root], "2025-03-12", "2025-03-12", tmp_path / "out",
                                production="20261221", mode=rcm.RCM("SC50M"))
    report = validate_dataset(paths[0], "catalogue")
    assert report.ok, report.checks


@pytest.mark.parametrize("name, ok", [
    (NAME, True),
    (NAME.replace("SC50M", "SC30MHV"), True),
    (NAME.replace("SC50M", "SC50MHIPRFCP"), True),
    (NAME.replace("SC50M", "3M"), True),
    (NAME.replace("SC50M", "SC50MD"), False),  # the beam, not its family
    (NAME.replace("SC50M", "IW"), False),      # an S1 mode on an RCM mission
    (NAME.replace("RCM1", "RCM4"), False),
    (NAME.replace("RCM1", "S1A"), False),      # a beam family on an S1 mission
    (f"S1A_coaligned_catalogue_IW_20241126_20250630_20261117_DH_{PRODUCT}_0.1.parquet", None),
])
def test_rcm_file_names(tmp_path, name, ok):
    if ok is None:
        return
    report = validate_dataset(save(tmp_path, rcm_frame(), name, metadata=META), "catalogue")
    assert (statuses(report)["Filename convention"] == "PASS") == ok, report.checks


def test_every_real_rcm_beam_has_a_spec_family():
    beams = (
        "sc50ma sc50md sc50me sc50mcpa sc50mcpb sc50mhva sc50mhiprfa sc50mhiprfcpb sc30ma sc30mcpd "
        "sc30mhvb sc100ma sc100mcpa sc100mhvd sclna sclnd sclncpc scsda 3m1 3m32 3mcp5 3mhv2 5m12 "
        "5mcp1 5mhv23 16m9 16mcp10 16mhv3 fsl12 fslcp3 qp22").split()
    for beam in beams:
        family = spec.rcm_beam_family(beam)
        assert spec.is_rcm_mode(family), (beam, family)
    for not_a_family in ("SC50MD", "3M32", "IW", "WV", "SC", "SCLNA", "RCM", "", None, 3):
        assert not spec.is_rcm_mode(not_a_family), not_a_family


def test_mission_and_mode_patterns_can_be_put_inside_a_larger_one():
    """They are groups: ``X_<pattern>_Y`` must not split at their ``|``."""
    import re

    from soba_reference_repo import missions

    units = re.compile(rf"<{missions.UNIT_RE.pattern}>")
    assert [bool(units.fullmatch(f"<{m}>")) for m in ("S1A", "RCM3", "S1E", "RCM4")] == [
        True, True, False, False]
    assert not units.fullmatch("<S1A") and not units.fullmatch("RCM1>")
    modes = re.compile(rf"_{spec.RCM_SAR_MODE_RE.pattern}_")
    assert modes.fullmatch("_SC50M_") and modes.fullmatch("_16MCP_")
    assert not modes.fullmatch("_SC50M")
    assert [missions.RCM.is_unit(m) for m in ("RCM1", "S1A", "RCM", None)] == [
        True, False, False, False]


def test_rcm_columns_and_empty_sar_columns(tmp_path):
    report = validate_dataset(save(tmp_path, rcm_frame().drop(columns="sar_beam"), NAME,
                                   metadata=META), "catalogue")
    assert statuses(report)["Required columns"] == "FAIL"
    # RCM has no OCN / SLC product: a value there is an error, not a missing twin.
    filled = rcm_frame().assign(sar_safe_ocn="S1A_IW_OCN__2SDV_x.SAFE")
    report = validate_dataset(save(tmp_path, filled, NAME, metadata=META), "catalogue")
    assert statuses(report)["SAFE identities"] == "FAIL"


def test_beam_must_belong_to_the_family_of_the_filename(tmp_path):
    report = validate_dataset(save(tmp_path, rcm_frame(beam="SCLNA"), NAME, metadata=META),
                              "catalogue")
    assert statuses(report)["Beam matches the filename mode"] == "FAIL"
    report = validate_dataset(save(tmp_path, rcm_frame().assign(sar_beam=None), NAME,
                                   metadata=META), "catalogue")
    assert statuses(report)["Beam matches the filename mode"] == "FAIL"


def test_safe_unit_must_match_the_mission(tmp_path):
    report = validate_dataset(save(tmp_path, rcm_frame(unit="RCM2"), NAME, metadata=META),
                              "catalogue")
    assert statuses(report)["SAFE unit matches the filename"] == "FAIL"


def test_rcm_curated_provenance(tmp_path):
    name = NAME.replace("coaligned_catalogue", "curated")
    frame = rcm_frame().assign(_curation_mission="RCM1", _curation_row=range(3))
    meta = {**META, "source_catalogue_dataset": NAME, "dataset_version": "0.1",
            "production_date": "20261117"}
    report = validate_dataset(save(tmp_path, frame, name, metadata=meta), "curated")
    assert report.ok, report.checks
    wrong = frame.assign(_curation_mission="RCM2")
    report = validate_dataset(save(tmp_path, wrong, name, metadata=meta), "curated")
    assert statuses(report)["Curation provenance"] == "FAIL"
