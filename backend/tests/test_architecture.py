"""Structure rules that keep the codebase easy to work on one folder at a time.

Layers (lower may never import higher):
  core < llm < {planning, authoring, rendering, media, quality} < jobs < api
p2l_runtime (bare-name modules for the Manim subprocess) may only use p2l.core.
"""

import ast
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
LAYER = {"core": 0, "llm": 1, "planning": 2, "authoring": 2, "rendering": 2, "media": 2,
         "quality": 2, "jobs": 3, "api": 4}
MAX_LINES = 800
# Existing large files, allowed until they are split. Do not add to this list.
LARGE_FILE_ALLOWLIST = {
    "p2l/jobs/video_generator.py", "p2l/core/schemas.py", "p2l/core/domain_guidance.py",
    "p2l/planning/storyboard.py", "p2l/authoring/generation_prompts.py", "p2l/llm/config.py",
}


def _p2l_imports(path: Path):
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] == "p2l":
            yield node.module
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] == "p2l":
                    yield alias.name


def _modules(root: str):
    return [p for p in (BACKEND / root).rglob("*.py") if "__pycache__" not in p.parts]


def test_packages_only_import_downward():
    bad = []
    for path in _modules("p2l"):
        rel = path.relative_to(BACKEND / "p2l").parts
        if len(rel) < 2 or rel[0] not in LAYER:
            continue
        for module in _p2l_imports(path):
            parts = module.split(".")
            if len(parts) > 1 and parts[1] in LAYER and LAYER[parts[1]] > LAYER[rel[0]]:
                bad.append(f"{path.relative_to(BACKEND).as_posix()} imports {module}")
    assert not bad, "upward imports:\n" + "\n".join(bad)


def test_runtime_modules_stay_independent_of_the_app():
    bad = [f"{p.name} imports {m}" for p in _modules("p2l_runtime") for m in _p2l_imports(p)
           if not m.startswith("p2l.core")]
    assert not bad, bad


def test_no_new_oversized_files():
    big = []
    for path in _modules("p2l") + _modules("p2l_runtime"):
        rel = path.relative_to(BACKEND).as_posix()
        n = sum(1 for _ in path.open(encoding="utf-8"))
        if n > MAX_LINES and rel not in LARGE_FILE_ALLOWLIST and not rel.startswith("p2l_runtime/"):
            big.append(f"{rel}: {n} lines")
    assert not big, f"split these (limit {MAX_LINES}):\n" + "\n".join(big)


def test_no_sys_path_hacks_outside_the_entry_point():
    offenders = [p.relative_to(BACKEND).as_posix()
                 for p in _modules("p2l") + _modules("tests")
                 if "sys.path.insert" in p.read_text(encoding="utf-8")
                 and p.name not in {"main.py", "test_architecture.py"}]
    assert not offenders, offenders


def test_no_source_file_is_hidden_by_gitignore():
    """A broad ignore rule once swallowed backend/p2l/media/, so CI on a fresh
    clone failed while everything passed locally."""
    import shutil
    import subprocess

    if not shutil.which("git") or not (BACKEND.parent / ".git").exists():
        return
    files = [p.relative_to(BACKEND.parent).as_posix() for p in _modules("p2l") + _modules("p2l_runtime")]
    result = subprocess.run(["git", "check-ignore", "--no-index", *files], cwd=BACKEND.parent,
                            capture_output=True, text=True)
    assert result.stdout.strip() == "", "ignored source files:\n" + result.stdout
