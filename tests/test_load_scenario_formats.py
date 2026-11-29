"""``load_scenario`` accepts a ``scenario.json`` file, a directory holding
one, and a ZIP archive holding one. All three funnel through the same
validator; a file in the old format is refused with a pointer to the web
app's importer.
"""

from __future__ import annotations

import json
import pathlib
import zipfile

import pytest

from jupedsim_scenarios import ScenarioFormatError, load_scenario

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "corridor_simple.json"
LEGACY = pathlib.Path(__file__).parent / "legacy_inputs"


def test_load_json_file():
    s = load_scenario(str(FIXTURE))
    assert s.walkable_polygon.geom_type == "Polygon"
    assert s.model_type == "CollisionFreeSpeedModelTordeux2016"
    assert s.seed == 42


def test_load_zip_holding_scenario_json(tmp_path):
    archive = tmp_path / "export.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("scenario.json", FIXTURE.read_text())
    s = load_scenario(str(archive))
    assert s.raw == json.loads(FIXTURE.read_text())


def test_load_directory_holding_scenario_json(tmp_path):
    (tmp_path / "scenario.json").write_text(FIXTURE.read_text())
    s = load_scenario(str(tmp_path))
    assert s.raw == json.loads(FIXTURE.read_text())


def test_load_directory_without_scenario_json_raises(tmp_path):
    (tmp_path / "README.md").write_text("# how to run\n")
    with pytest.raises(ValueError, match="expected one scenario.json, found 0"):
        load_scenario(str(tmp_path))


def test_load_directory_with_several_jsons_and_no_scenario_json_raises(tmp_path):
    (tmp_path / "a.json").write_text(FIXTURE.read_text())
    (tmp_path / "b.json").write_text(FIXTURE.read_text())
    with pytest.raises(ValueError, match="expected one scenario.json, found 2"):
        load_scenario(str(tmp_path))


def test_load_corrupt_zip_raises_valueerror(tmp_path):
    bad = tmp_path / "broken.zip"
    bad.write_bytes(b"this is not a zip file")
    with pytest.raises(ValueError, match="not a valid ZIP archive"):
        load_scenario(str(bad))


def test_load_directory_ignores_readme_requirements_and_run_py(tmp_path):
    """The export zip also ships README.md, requirements.txt and run.py."""
    (tmp_path / "scenario.json").write_text(FIXTURE.read_text())
    (tmp_path / "README.md").write_text("# how to run\n")
    (tmp_path / "requirements.txt").write_text("jupedsim-scenarios[viz]\n")
    (tmp_path / "run.py").write_text("print('hi')\n")
    (tmp_path / "sweep.json").write_text("{}")
    s = load_scenario(str(tmp_path))
    assert s.raw["format_version"] == 3


def test_load_zip_ignores_other_members(tmp_path):
    archive = tmp_path / "jps_export.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("scenario.json", FIXTURE.read_text())
        zf.writestr("background.png", b"\x89PNG")
        zf.writestr("README.md", "# how to run\n")
        zf.writestr("run.py", "print('hi')\n")
    s = load_scenario(str(archive))
    assert s.raw["format_version"] == 3


def test_load_validates_the_document(tmp_path):
    data = json.loads(FIXTURE.read_text())
    del data["start_areas"]
    path = tmp_path / "scenario.json"
    path.write_text(json.dumps(data))
    with pytest.raises(ScenarioFormatError) as excinfo:
        load_scenario(str(path))
    assert "start_areas" in str(excinfo.value)


@pytest.mark.parametrize("name", ["waiting-stage-corridor", "journeys.zip"])
def test_old_directory_or_zip_names_the_app_importer(name):
    with pytest.raises(ScenarioFormatError, match="web app") as excinfo:
        load_scenario(LEGACY / name)
    assert excinfo.value.path == "format_version"


def test_old_self_contained_json_names_the_app_importer(tmp_path):
    data = json.loads((LEGACY / "waiting-stage-corridor" / "config.json").read_text())
    data["walkable_area_wkt"] = (LEGACY / "waiting-stage-corridor" / "geometry.wkt").read_text()
    path = tmp_path / "old.json"
    path.write_text(json.dumps(data))
    with pytest.raises(ScenarioFormatError, match="old scenario format"):
        load_scenario(path)
