import argparse
import json
import os
import subprocess
import sys
import tokenize
from collections import Counter
from pathlib import Path


def python_files(paths: list[str]) -> list[Path]:
    files: set[Path] = set()
    for name in paths:
        path = Path(name)
        if path.is_dir():
            files.update(path.rglob("*.py"))
        elif path.is_file() and path.suffix == ".py":
            files.add(path)
        else:
            raise ValueError(f"Not a Python file or directory: {name}")
    if not files:
        raise ValueError("No Python files found")
    return sorted(files)


def bandit(files: list[Path]) -> tuple[list[str], bool]:
    process = subprocess.run(
        [
            sys.executable, "-m", "bandit", "-q", "--exit-zero", "-f", "json",
            *(str(path) for path in files),
        ],
        capture_output=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        check=False,
    )
    if process.returncode:
        raise ValueError(f"Bandit failed ({process.returncode}): {process.stderr.strip()}")
    report = json.loads(process.stdout)
    findings, errors = report["results"], report["errors"]
    counts = Counter(item["issue_severity"] for item in findings)
    lines = [
        f"Files analyzed: {len(files)}",
        f"Findings: {len(findings)}. HIGH: {counts['HIGH']}. "
        f"MEDIUM: {counts['MEDIUM']}. LOW: {counts['LOW']}.",
        f"Scanning errors: {len(errors)}",
    ]
    for error in errors:
        filename = error["filename"].replace("\\", "/")
        lines.append(f"ERROR {filename}: {error['reason']}")
    for item in findings:
        filename = item["filename"].replace("\\", "/")
        lines.append(
            f"{filename}:{item['line_number']} "
            f"[{item['issue_severity']}/{item['issue_confidence']}] "
            f"{item['test_id']} {item['issue_text']}"
        )
    lines.append("Failure threshold: HIGH or scanning errors")
    return lines, not errors and counts["HIGH"] == 0


def radon(files: list[Path]) -> tuple[list[str], bool]:
    from radon.complexity import add_inner_blocks, average_complexity, cc_rank, cc_visit

    blocks = []
    failures = []
    errors = []
    for path in files:
        try:
            with tokenize.open(path) as source:
                found = add_inner_blocks(cc_visit(source.read()))
        except (OSError, SyntaxError, UnicodeError) as error:
            errors.append(f"ERROR {path.as_posix()}: {error}")
            continue
        blocks.extend(found)
        for block in found:
            if block.complexity >= 11:
                name = block.fullname if hasattr(block, "fullname") else block.name
                failures.append(
                    f"{path.as_posix()}:{block.lineno} {name} "
                    f"- {cc_rank(block.complexity)} ({block.complexity})"
                )
    average = average_complexity(blocks)
    lines = [
        f"Files analyzed: {len(files)}. Blocks analyzed: {len(blocks)}.",
        f"Average complexity: {cc_rank(average)} ({average:.2f})",
        f"Blocks with complexity C-F: {len(failures)}",
        f"Scanning errors: {len(errors)}",
        *errors,
        *sorted(failures),
        "Failure threshold: C or higher (complexity >= 11), or scanning errors",
    ]
    return lines, not errors and not failures


def main() -> int:
    parser = argparse.ArgumentParser(description="Run identical Python analysis locally and in CI.")
    parser.add_argument("tool", choices=("bandit", "radon"))
    parser.add_argument("paths", nargs="*", default=["src"])
    args = parser.parse_args()
    try:
        files = python_files(args.paths)
        lines, passed = {"bandit": bandit, "radon": radon}[args.tool](files)
    except (OSError, ValueError, KeyError) as error:
        lines, passed = [f"ERROR: {error}"], False
    lines.append(f"Result: {'PASS' if passed else 'FAIL'}")
    output = "\n".join(lines) + "\n"
    print(output, end="")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as report:
            report.write(f"### {args.tool.title()}\n\n")
            report.writelines(f"    {line}\n" for line in lines)
            report.write("\n")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
