import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "run_analysis.py"


@pytest.fixture(autouse=True)
def isolate_github_summary(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)


def branching_function(branches: int, *, nested: bool = False) -> str:
    indent = "    " if nested else ""
    source = "def outer():\n" if nested else ""
    source += f"{indent}def example(value):\n"
    source += "".join(
        f"{indent}    if value == {number}:\n{indent}        return {number}\n"
        for number in range(branches)
    )
    return source + f"{indent}    return -1\n"


@pytest.mark.parametrize(
    ("tool", "source", "expected_code", "expected_output"),
    [
        ("radon", branching_function(9), 0, "Blocks with complexity C-F: 0"),
        ("radon", branching_function(10), 1, "- C (11)"),
        ("radon", branching_function(25), 1, "- D (26)"),
        ("radon", branching_function(10, nested=True), 1, "- C (11)"),
        ("radon", "def broken(:\n", 1, "Scanning errors: 1"),
        ("radon", "def example():\n    return 'Привет'\n", 0, "Result: PASS"),
        ("bandit", 'password = "example"\n', 0, "LOW: 1"),
        ("bandit", 'host = "0.0.0.0"\n', 0, "MEDIUM: 1"),
        (
            "bandit",
            "import subprocess\ndef example(command):\n"
            "    return subprocess.run(command, shell=True)\n",
            1,
            "HIGH: 1",
        ),
        ("bandit", "def broken(:\n", 1, "Scanning errors: 1"),
    ],
)
def test_analysis_thresholds_match_locally_and_in_ci(
    tmp_path: Path, tool: str, source: str, expected_code: int, expected_output: str,
) -> None:
    target = tmp_path / "sample.py"
    target.write_text(source, encoding="utf-8")
    summary = tmp_path / "summary.md"
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
    env.pop("GITHUB_STEP_SUMMARY", None)
    command = [sys.executable, str(SCRIPT), tool, str(target)]
    local = subprocess.run(command, env=env, capture_output=True, encoding="utf-8", check=False)
    ci = subprocess.run(
        command, env={**env, "GITHUB_STEP_SUMMARY": str(summary)},
        capture_output=True, encoding="utf-8", check=False,
    )
    assert local.returncode == ci.returncode == expected_code, (local.stderr, ci.stderr)
    assert local.stdout == ci.stdout
    assert expected_output in local.stdout
    report = summary.read_text(encoding="utf-8")
    assert all(f"    {line}\n" in report for line in local.stdout.splitlines())


@pytest.mark.parametrize("tool", ["bandit", "radon"])
@pytest.mark.parametrize("missing", [False, True])
def test_analysis_fails_without_input_files(tmp_path: Path, tool: str, missing: bool) -> None:
    target = tmp_path / "missing" if missing else tmp_path
    result = subprocess.run(
        [sys.executable, str(SCRIPT), tool, str(target)],
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8"},
        capture_output=True, encoding="utf-8", check=False,
    )
    assert result.returncode == 1
    assert "ERROR:" in result.stdout


@pytest.mark.parametrize("tool", ["bandit", "radon"])
def test_analysis_scans_large_directory(tmp_path: Path, tool: str) -> None:
    for number in range(59):
        (tmp_path / f"sample_{number}.py").write_text("value = 0\n", encoding="utf-8")
    violation = (
        "import subprocess\ndef example(command):\n"
        "    return subprocess.run(command, shell=True)\n"
        if tool == "bandit" else branching_function(10)
    )
    (tmp_path / "violation.py").write_text(violation, encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(SCRIPT), tool, str(tmp_path)],
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8"},
        capture_output=True, encoding="utf-8", check=False,
    )
    assert result.returncode == 1
    assert "Files analyzed: 60" in result.stdout
    assert "violation.py" in result.stdout
    assert "HIGH: 1" in result.stdout if tool == "bandit" else "- C (11)" in result.stdout
