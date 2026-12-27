"""What gets installed on which machine, read from the project's own files."""

import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest
from packaging.markers import Marker
from packaging.requirements import Requirement

ROOT = Path(__file__).parent.parent
APPLE_ONLY = ["huggingface-hub", "mlx-whisper"]
APPLE_SILICON = {"sys_platform": "darwin", "platform_machine": "arm64"}
OTHER_MACHINES = [
    {"sys_platform": "linux", "platform_machine": "x86_64"},
    {"sys_platform": "linux", "platform_machine": "aarch64"},
    {"sys_platform": "darwin", "platform_machine": "x86_64"},
    {"sys_platform": "win32", "platform_machine": "AMD64"},
]


def toml(name):
    return tomllib.loads((ROOT / name).read_text(encoding="utf-8"))


def assert_apple_silicon_only(marker):
    assert marker is not None
    assert Marker(marker).evaluate(APPLE_SILICON)
    assert not any(Marker(marker).evaluate(machine) for machine in OTHER_MACHINES)


@pytest.mark.parametrize("name", APPLE_ONLY)
def test_the_apple_libraries_are_required_only_on_apple_silicon(name):
    requirements = [Requirement(line) for line in toml("pyproject.toml")["project"]["dependencies"]]
    (requirement,) = [r for r in requirements if r.name == name]
    assert_apple_silicon_only(str(requirement.marker) if requirement.marker else None)


@pytest.mark.parametrize("name", APPLE_ONLY)
def test_the_lock_file_installs_the_apple_libraries_only_on_apple_silicon(name):
    packages = toml("uv.lock")["package"]
    (project,) = [p for p in packages if p["name"] == "media-transcribe"]
    (dependency,) = [d for d in project["dependencies"] if d["name"] == name]
    assert_apple_silicon_only(dependency.get("marker"))


def test_ci_runs_the_check_on_linux_and_macos():
    workflow = (ROOT / ".github/workflows/check.yml").read_text(encoding="utf-8")
    for needed in ("ubuntu-latest", "macos-latest", "scripts/check", "ripgrep", "timeout-minutes"):
        assert needed in workflow


def test_the_check_fails_when_ripgrep_is_missing(tmp_path):
    # Only what the script needs to get as far as its first step, and no rg.
    for tool in ("bash", "dirname"):
        (tmp_path / tool).symlink_to(shutil.which(tool))
    done = subprocess.run(
        [str(tmp_path / "bash"), str(ROOT / "scripts/check")],
        env={"PATH": str(tmp_path)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 1
    assert "ripgrep" in done.stderr


def test_an_import_contract_keeps_the_http_client_in_the_cloud_module():
    contracts = toml("pyproject.toml")["tool"]["importlinter"]["contracts"]
    (contract,) = [c for c in contracts if c["name"] == "Only cloud talks HTTP"]
    modules = {
        f"media_transcribe.{p.stem}"
        for p in (ROOT / "src/media_transcribe").glob("*.py")
        if p.stem not in ("__init__", "cloud")
    }
    assert set(contract["source_modules"]) == modules
    assert set(contract["forbidden_modules"]) == {"urllib", "http"}


def test_the_readme_names_both_run_locks_and_both_media_folders():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for name in ("library.db.lock", "library.db.lock.cloud", "library-media/"):
        assert f"`{name}`" in readme
    assert "`library-media/cloud/`" in readme
