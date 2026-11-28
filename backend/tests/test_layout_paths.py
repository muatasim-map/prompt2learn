"""Guards for the file paths the backend depends on after the package move.

Each of these broke silently once (or would): a wrong path does not fail an
import, it fails a render, a probe or stale-build detection at runtime.
"""

import inspect
from pathlib import Path

from p2l.authoring import scene_tools
from p2l.core import app_build
from p2l.jobs import video_generator
from p2l.media import media_paths
from p2l.rendering.concat_video import _manim_env

BACKEND = Path(__file__).resolve().parents[1]


def test_project_root_is_the_repository_root():
    assert media_paths.PROJECT_ROOT == BACKEND.parent
    assert (media_paths.PROJECT_ROOT / "backend").is_dir()
    assert media_paths.MEDIA_DIR == BACKEND.parent / "media"


def test_render_subprocess_can_import_runtime_modules(tmp_path):
    entries = _manim_env(tmp_path)["PYTHONPATH"].split(__import__("os").pathsep)
    runtime = BACKEND / "p2l_runtime"
    assert str(tmp_path) == entries[0]                      # scene dir (visual_primitives copy)
    assert str(runtime) in entries and (runtime / "sitecustomize.py").exists()
    assert str(BACKEND) in entries                          # p2l.* for visual_systems


def test_probe_runner_path_exists():
    source = inspect.getsource(scene_tools.SceneToolbox)
    assert 'parents[1] / "rendering" / "scene_probe_runner.py"' in source
    assert (BACKEND / "p2l" / "rendering" / "scene_probe_runner.py").exists()


def test_visual_primitives_copy_source_exists():
    source = inspect.getsource(video_generator.generate_rendering_workflow)
    assert '"p2l_runtime" / "visual_primitives.py"' in source
    assert (BACKEND / "p2l_runtime" / "visual_primitives.py").exists()


def test_build_id_covers_every_subpackage_file():
    hashed = {p.relative_to(BACKEND).as_posix()
              for d in app_build.PACKAGE_DIRS for p in d.rglob("*.py")}
    assert "p2l/jobs/video_generator.py" in hashed
    assert "p2l_runtime/visual_primitives.py" in hashed


def test_build_id_changes_when_a_nested_file_changes(monkeypatch, tmp_path):
    pkg = tmp_path / "p2l" / "deep"
    pkg.mkdir(parents=True)
    f = pkg / "m.py"
    f.write_text("a = 1\n", encoding="utf-8")
    monkeypatch.setattr(app_build, "PACKAGE_DIRS", (tmp_path / "p2l",))
    monkeypatch.setattr(app_build, "BACKEND_DIR", tmp_path)
    monkeypatch.setattr(app_build, "FRONTEND_DIR", tmp_path / "none")
    before = app_build.compute_build_id()
    f.write_text("a = 2\n", encoding="utf-8")
    assert app_build.compute_build_id() != before


def test_studio_page_serves_the_build_or_explains_how_to_build_it(tmp_path, monkeypatch):
    from p2l.api import main

    monkeypatch.setattr(main, "FRONTEND_DIR", tmp_path)
    client = main.app.test_client()
    missing = client.get("/")
    assert missing.status_code == 503 and b"npm run build" in missing.data

    (tmp_path / "index.html").write_text('<meta content="__P2L_BUILD__">', encoding="utf-8")
    page = client.get("/")
    assert page.status_code == 200 and b"__P2L_BUILD__" not in page.data
    assert app_build.FRONTEND_DIR == BACKEND.parent / "frontend" / "dist"


def test_api_defaults_are_flash_lite_two_minutes_and_fresh_caches():
    from p2l.llm import config

    assert config.DEFAULT_MODEL == "gemini-3.5-flash-lite"
    assert config.DEFAULT_DURATION_SECONDS == 120
    source = inspect.getsource(__import__("p2l.api.main", fromlist=["x"]).generate_video)
    assert "data.get('bypass_cache', True)" in source and "data.get('bypass_scene_cache', True)" in source
