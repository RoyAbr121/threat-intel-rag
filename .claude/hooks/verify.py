"""Claude Code hooks: ruff after each edit, mypy then pytest at the end of a turn.

Registered in .claude/settings.json. Claude Code passes the event as JSON on
stdin. Exit code 2 sends stderr back to Claude, which fixes the problem before
handing the change to the developer. Pre-commit and CI remain the final gates.
"""

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

PROJECT = Path(__file__).resolve().parents[2]

# Claude Code's exit-code contract: 2 = report stderr to Claude and make it act;
# any other non-zero = show stderr to the developer, without blocking
REPORT_TO_CLAUDE = 2
REPORT_TO_DEVELOPER = 1

# keep the tail: the summary lines of mypy and pytest come last
_MAX_OUTPUT_LINES = 60


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    # sys.executable is the project venv's Python (the hook starts via `uv run`),
    # so every tool runs at the version uv.lock pins
    return subprocess.run(
        [sys.executable, "-m", *args], cwd=PROJECT, capture_output=True, text=True
    )


def _tail(result: subprocess.CompletedProcess[str]) -> str:
    lines = (result.stdout + result.stderr).strip().splitlines()

    return "\n".join(lines[-_MAX_OUTPUT_LINES:])


def on_edit(event: dict[str, Any]) -> int:
    path = Path(event.get("tool_input", {}).get("file_path", "")).resolve()
    is_python = path.suffix == ".py"
    is_in_project = path.is_relative_to(PROJECT)
    # same exclusion as pyproject.toml and .pre-commit-config.yaml
    is_migration = "alembic" in path.parts and "versions" in path.parts

    if not is_python or not is_in_project or is_migration:
        return 0

    _run("ruff", "check", "--fix", "--quiet", str(path))
    _run("ruff", "format", "--quiet", str(path))
    remaining = _run("ruff", "check", str(path))

    if remaining.returncode != 0:
        message = f"ruff found problems it cannot fix:\n{_tail(remaining)}"
        print(message, file=sys.stderr)
        return REPORT_TO_CLAUDE

    return 0


def _python_changed() -> bool:
    # --untracked-files=all lists new files individually, not just their folder
    status = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all"],
        cwd=PROJECT,
        capture_output=True,
        text=True,
    )

    return any(line.rstrip().endswith(".py") for line in status.stdout.splitlines())


def on_stop(event: dict[str, Any]) -> int:
    if not _python_changed():
        return 0

    # True when Claude is already continuing because this hook failed once.
    # A second failure goes to the developer instead, so it can never loop.
    is_retry = bool(event.get("stop_hook_active"))
    failure_code = REPORT_TO_DEVELOPER if is_retry else REPORT_TO_CLAUDE

    for args in (("mypy", "src", "tests"), ("pytest", "-q")):
        result = _run(*args)

        if result.returncode != 0:
            print(f"{args[0]} failed:\n{_tail(result)}", file=sys.stderr)
            return failure_code

    return 0


def main() -> None:
    handlers = {"edit": on_edit, "stop": on_stop}
    handler = handlers[sys.argv[1]]
    event = json.load(sys.stdin)

    sys.exit(handler(event))


if __name__ == "__main__":
    main()
