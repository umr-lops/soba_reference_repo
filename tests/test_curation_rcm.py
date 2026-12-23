"""RCM catalogues through curation and the altimeter report profile."""

import pytest

from soba_reference_repo import curation
from soba_reference_repo.reports import grd_catalogue as iw
from soba_reference_repo.reports import rcm_catalogue as rcm_report

PRODUCT = "CMEMS-WAV-L3-ALTI-TAC"
NAME = f"RCM2_coaligned_catalogue_SC50M_20251120_20251122_20261117_DH_{PRODUCT}_0.1.parquet"


def test_rcm_catalogue_names_are_accepted():
    mission, mode, start, stop, _, pol, product, version = curation._curated_filename_parts(NAME)
    assert (mission, mode, start, stop, pol, product, version) == (
        "RCM2", "SC50M", "20251120", "20251122", "DH", "CMEMS-WAV-L3-ALTI-TAC", "0.1")


def test_curated_rcm_name_keeps_the_source_identity():
    name = curation.curated_filename(
        NAME, "20261221", "0.2", override_dates=("20251121", "20251122"))
    assert name == f"RCM2_curated_SC50M_20251121_20251122_20261221_DH_{PRODUCT}_0.2.parquet"


@pytest.mark.parametrize("name", [
    "RCM4_coaligned_catalogue_SC50M_20251120_20251122_20261117_DH_X_0.1.parquet",
    "RCM1_coaligned_catalogue_IW_20251120_20251122_20261117_DH_X_0.1.parquet",
    "RCM1_coaligned_catalogue_SC50M_20251120_20251122_20261117_HH_X_0.1.parquet",
])
def test_invalid_rcm_names_are_refused(name):
    with pytest.raises(ValueError):
        curation._curated_filename_parts(name)


def test_rcm_report_profile_overrides_the_s1_one():
    profile = rcm_report.profile_of("alti", "SC50M")
    assert profile["stem"] == "RCM_catalogue_SC50M_ALTI"
    assert "SC50M family" in profile["scope"]
    assert "sar_beam" in profile["columns"]


@pytest.mark.parametrize("family", sorted(iw.PROFILES))
def test_every_family_has_an_rcm_report_profile(family):
    profile = rcm_report.profile_of(family, "SCLN")
    assert profile["stem"].startswith("RCM_catalogue_SCLN_")
    assert "SCLN family" in profile["scope"]
    assert profile["histograms"] == iw.PROFILES[family]["histograms"]
    assert "sar_beam" in profile["columns"]


def test_a_family_without_rcm_profile_is_refused(monkeypatch):
    monkeypatch.delitem(rcm_report.PROFILES, "scat")
    with pytest.raises(NotImplementedError, match="no RCM report"):
        rcm_report.profile_of("scat", "SC50M")
    assert not rcm_report.has_report("scat")


def test_s1_profile_is_unchanged():
    assert iw.profile_of("alti") is iw.PROFILES["alti"]
    assert iw._profile({"family": "alti"}) is iw.PROFILES["alti"]  # a dict built by hand


def test_the_s1_curation_sentence_is_the_one_of_before():
    assert iw.CURATION_STEP == (
        "Curation: umr-lops/soba_reference_repo soba_curate_dataset (IW recipe), one curated "
        "file per catalogue; the rules are applied in cascade and are listed in the Curation "
        "section.")
    words = iw.wording({"family": "alti", "kind": "curated"})
    assert words["production"][-1] == iw.CURATION_STEP


@pytest.mark.parametrize("reference,expected", [
    ("altimeter", True), ("swot", True), ("scat", True), ("buoy", False)])
def test_has_report_names_the_curation_references(reference, expected):
    assert rcm_report.has_report(reference) is expected
    assert iw.has_report(reference) is expected


def test_each_module_reads_the_names_of_its_own_platform():
    with pytest.raises(ValueError, match="not a Sentinel-1 IW"):
        iw.describe_file(NAME)
    with pytest.raises(ValueError, match="not a RCM"):
        rcm_report.describe_file(NAME.replace("RCM2", "S1A").replace("SC50M", "IW"))
    assert rcm_report.describe_file(NAME)["mode"] == "SC50M"


def test_a_new_mission_only_needs_a_platform():
    """What a mission changes is in its Platform; the reference profiles stay the shared ones."""
    import re

    name_re = re.compile(
        r"^(?P<sat>NS[12])_(?P<kind>coaligned_catalogue|curated)_(?P<mode>SM)_\d{8}_\d{8}_\d{8}_"
        r"(?P<pol>[A-Z]{2})_(?P<ref>[A-Za-z0-9.-]+?)_(?P<version>\d+\.\d+)\.parquet$")
    newsar = iw.Platform(name="NS", name_re=name_re, title="NewSAR {mode}", scene="NS GRD",
                         unit="NewSAR satellite", recipe="NS",
                         profiles={"alti": {"stem": "NS_catalogue_{mode}_ALTI"}})
    info = iw.describe_file("NS1_coaligned_catalogue_SM_20250101_20250102_20261221_DV_"
                            "CCI-SEA-STATE-ALTI-L2-V5_0.1.parquet", newsar)
    assert (info["family"], info["section"], info["mode"]) == ("alti", "CCI", "SM")
    profile = iw.profile_of("alti", newsar, "SM")
    assert profile["stem"] == "NS_catalogue_SM_ALTI"
    assert profile["histograms"] is iw.PROFILES["alti"]["histograms"]
    assert iw.has_report("altimeter", newsar) and not iw.has_report("swot", newsar)
    collected = {"family": "alti", "kind": "curated", "mode": "SM", "sar": newsar}
    assert iw.stem(collected) == "NS_curated_SM_ALTI"
    assert "(NS recipe)" in iw.wording(collected)["production"][-1]


@pytest.mark.parametrize("mode,expected", [
    ("WV", False), ("IW", False), ("RCM", True), ("SC50M", True), ("16M", True), (None, False)])
def test_is_rcm_takes_any_recipe_value(mode, expected):
    assert curation.is_rcm(mode) is expected
    assert curation.is_safe_level(mode) is (expected or mode == "IW")



def test_the_curation_tables_of_an_rcm_report_read_rcm_sources():
    """The curated report lists its sources: an RCM report reads their names as RCM ones."""
    rule = {"id": "no_rain", "name": "rain", "clauses": [["imerg_rainrate", "eq", 0]]}
    source = {"mission": "RCM2", "path": NAME, "rules": [rule], "steps": [], "input_rows": 10,
              "curated_rows": 8}
    tables = iw.curation_tables({"sar": rcm_report.RCM}, {"sources": [source]})
    section = rcm_report.describe_file(NAME)["section"]
    assert tables["files"] == [(section, NAME, 10, 8, 80.0)]
    assert tables["rules"][0][3] == f"{section} RCM2"


# ----------------------------------------------------------------------- one report per beam family

@pytest.fixture
def rcm_alti_catalogues(tmp_path):
    from test_coalign_rcm import GRD, item, point, write_beam

    from soba_reference_repo.coalign import rcm
    from soba_reference_repo.coalign.catalogue import build_catalogues

    fields = {"swh": 2.0, "swh_quality_level": 3, "swh_adjusted": 2.1, "swh_denoised": 2.2,
              "swh_uncertainty": 0.1, "swh_rejection_flags": 0}
    root = tmp_path / "ref"
    for beam, safe in (("sc50md", GRD), ("sclna", GRD.replace("SC50MD", "SCLNA"))):
        write_beam(root, "2025-03-12", beam,
                   [item(safe, [point(1.0, 2.0, **fields)], beam=beam.upper())],
                   label="ESACCI_SEASTATE_L2P_V5")
    paths = []
    for family in ("SC50M", "SCLN"):               # one build per beam family
        built, _ = build_catalogues([root], "2025-03-12", "2025-03-12", tmp_path / "out",
                                    production="20261221", mode=rcm.RCM(family))
        paths += built
    return paths


def test_one_report_covers_one_beam_family(rcm_alti_catalogues):
    with pytest.raises(ValueError, match="one SAR mode"):
        rcm_report.collect(rcm_alti_catalogues)


def test_build_reports_writes_one_report_per_beam_family(rcm_alti_catalogues, tmp_path):
    results = rcm_report.build_reports(rcm_alti_catalogues, tmp_path / "report", version="0.1",
                                       production_date="20261221", compile_report=False)
    assert sorted(r["mode"] for r in results) == ["SC50M", "SCLN"]
    for result in results:
        mode = result["mode"]
        assert result["tex"] == tmp_path / "report" / mode / f"RCM_catalogue_{mode}_ALTI_0.1.tex"
        assert f"RCM {mode} &times; altimeters" in result["html"].read_text()
        assert f"{mode} family" in result["tex"].read_text()
        assert len(rcm_report.collect([p for p in rcm_alti_catalogues
                                       if f"_{mode}_" in p.name])["files"]) == 1
        assert (result["tex"].parent / "rcm_catalogue_report.json").is_file()


def test_the_rcm_command_writes_one_report_per_family(rcm_alti_catalogues, tmp_path, capsys):
    folder = rcm_alti_catalogues[0].parent
    assert rcm_report.main([str(folder), "--output-dir", str(tmp_path / "cli"), "--version",
                            "0.1", "--no-compile"]) == 0
    printed = capsys.readouterr().out
    assert "RCM_catalogue_SC50M_ALTI_0.1.tex" in printed
    assert "RCM_catalogue_SCLN_ALTI_0.1.tex" in printed

def test_rcm_recipe_without_report_profile_fails_before_curating(tmp_path, monkeypatch):
    from soba_reference_repo.curation.run import run_curate_recipe

    monkeypatch.delitem(rcm_report.PROFILES, "swot")

    name = "RCM1_coaligned_catalogue_SC50M_20251120_20251122_20261117_DH_" \
           "PODAAC-SWOT-KARIN-L2-WINDWAVE-D2_0.1.parquet"
    (tmp_path / name).write_bytes(b"")
    recipe = tmp_path / "recipe.toml"
    recipe.write_text(
        'mode = "RCM"\nreference = "swot"\noutput_dir = "run"\nproduction_date = "20261221"\n'
        f'version = "0.1"\nreport = true\n[[catalogues]]\nmission = "RCM1"\npath = "{name}"\n')
    with pytest.raises(ValueError, match="no RCM report"):
        run_curate_recipe(recipe)
    assert not (tmp_path / "run").exists()


def test_a_single_family_report_is_written_in_the_output_folder(rcm_alti_catalogues, tmp_path):
    from soba_reference_repo import spec

    sc50m = [p for p in rcm_alti_catalogues if "_SC50M_" in p.name]
    results = rcm_report.build_reports(sc50m, tmp_path / "one", version="0.1",
                                       production_date="20261221", compile_report=False)
    assert [r["tex"] for r in results] == [tmp_path / "one" / "RCM_catalogue_SC50M_ALTI_0.1.tex"]
    assert spec.rcm_beam_patterns("SC50M") == ["sc50m?"]


@pytest.mark.parametrize("beam", ["sc50md", "sclna", "scsda", "sc100mhva", "sc50mhiprfd", "3m32",
                                  "16mcp9", "16m12", "5m1", "5mhv3", "fsl4", "qp12", "sc30ma"])
def test_beam_patterns_select_exactly_the_family_of_a_beam(beam):
    import fnmatch

    from soba_reference_repo import spec

    families = {spec.rcm_beam_family(b) for b in
                ["sc50md", "sclna", "scsda", "sc100mhva", "sc50mhiprfd", "3m32", "16mcp9",
                 "16m12", "5m1", "5mhv3", "fsl4", "qp12", "sc30ma"]}
    own = spec.rcm_beam_family(beam)
    matching = {f for f in families
                if any(fnmatch.fnmatchcase(beam, p) for p in spec.rcm_beam_patterns(f))}
    assert matching == {own}


def _rcm_curation_recipe(tmp_path, mode, names):
    from soba_reference_repo.curation import read_recipe

    lines = [f'mode = "{mode}"', 'reference = "altimeter"', 'output_dir = "run"',
             'production_date = "20261221"', 'version = "0.1"']
    for name in names:
        (tmp_path / name).write_bytes(b"")
        lines += ["[[catalogues]]", f'mission = "{name[:4]}"', f'path = "{name}"']
    recipe = tmp_path / "recipe.toml"
    recipe.write_text("\n".join(lines) + "\n")
    return read_recipe(recipe)


def test_a_curation_mode_can_be_a_beam_family(tmp_path):
    name = ("RCM1_coaligned_catalogue_SC50M_20251120_20251122_20261117_DH_"
            "CCI-SEA-STATE-ALTI-L2-V5_0.1.parquet")
    other = name.replace("SC50M", "SCLN")
    assert _rcm_curation_recipe(tmp_path, "SC50M", [name])["mode"] == "SC50M"
    assert _rcm_curation_recipe(tmp_path, "RCM", [name, other])["mode"] == "RCM"
    with pytest.raises(ValueError, match="not of the beam family SC50M"):
        _rcm_curation_recipe(tmp_path, "SC50M", [name, other])
    with pytest.raises(ValueError, match="unsupported mode"):
        _rcm_curation_recipe(tmp_path, "SC50MX", [name])
