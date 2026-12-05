import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from harness.cli import find_repo_root, main


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    (tmp_path / "pyproject.toml").write_text("", encoding="utf-8")
    (tmp_path / "src" / "harness").mkdir(parents=True)
    return tmp_path


@pytest.mark.parametrize("config_kind", ["relative", "absolute", "default"])
def test_command_from_temporary_subdirectory(repository: Path, config_kind: str) -> None:
    source = find_repo_root(Path.cwd())
    shutil.copytree(source / "tests" / "fixtures", repository / "tests" / "fixtures")
    (repository / "configs").mkdir()
    shutil.copyfile(source / "configs" / "quick.yaml", repository / "configs" / "quick.yaml")
    shutil.copyfile(source / "configs" / "quick.yaml", repository / "configs" / "experiment.yaml")
    shutil.copyfile(
        source / "configs" / "system_instruction.txt",
        repository / "configs" / "system_instruction.txt",
    )
    working_directory = repository / "docs" / "nested"
    working_directory.mkdir(parents=True)
    command = [sys.executable, "-m", "harness", "plan"]
    if config_kind != "default":
        path = Path("configs/quick.yaml")
        command.extend(["--config", str(repository / path if config_kind == "absolute" else path)])
    result = subprocess.run(
        command, cwd=working_directory, capture_output=True, encoding="utf-8", check=False
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["job_count"] == 126


def test_missing_file_message(
    repository: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    working_directory = repository / "nested"
    working_directory.mkdir()
    monkeypatch.chdir(working_directory)
    assert main(["plan", "--config", "configs/missing.yaml"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert (
        captured.err == f"harness: config file not found: {repository / 'configs/missing.yaml'}\n"
    )
    assert Path.cwd() == working_directory


def test_missing_root_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["plan"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == f"harness: repository root not found from {tmp_path.resolve()}\n"


def test_first_matching_root(repository: Path) -> None:
    nested = repository / "nested"
    (nested / "src" / "harness").mkdir(parents=True)
    (nested / "pyproject.toml").write_text("", encoding="utf-8")
    assert find_repo_root(nested / "src") == nested
