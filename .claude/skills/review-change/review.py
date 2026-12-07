"""Mechanical steps of the /review-change skill: stage, check, show, apply, final.

A change is staged outside the repository as two copies of every file it
touches: `before` (the file as it is now, empty if the file is new) and
`proposed` (the copy Claude edits). The developer reviews the difference in
Cursor, and nothing in the repository changes until `apply`. SKILL.md holds
the procedure this script serves.

Usage:
    review.py start <name> <file>...   stage the files a change will touch
    review.py check <name>             ruff + mypy on the proposed .py files
    review.py show  <name>             print the diff, open Cursor diff tabs
    review.py apply <name>             copy the proposals into the repository
    review.py final <name>             Cursor diffs: last commit vs applied file
"""

import difflib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[3]
REVIEWS = Path(tempfile.gettempdir()) / "review-change"

# a change name becomes a folder name, so it must not be able to escape REVIEWS
_NAME_RE = re.compile(r"[\w-]+")


def _stage(name: str) -> Path:
    if not _NAME_RE.fullmatch(name):
        sys.exit(f"change name {name!r} may use only letters, digits, - and _")

    return REVIEWS / name


def _copies(name: str, rel: str) -> tuple[Path, Path]:
    # mirror the repository layout, so each copy keeps its real file name
    # and extension (Cursor highlights the syntax, ruff and mypy see .py)
    stage = _stage(name)

    return stage / "before" / rel, stage / "proposed" / rel


def _manifest(name: str) -> dict[str, bool]:
    """Map each staged file (repository-relative) to whether it is new."""
    path = _stage(name) / "files.json"

    if not path.exists():
        sys.exit(f"no staged change named {name!r}; run `start` first")

    files: dict[str, bool] = json.loads(path.read_text(encoding="utf-8"))

    return files


def _text(path: Path) -> list[str]:
    # bytes, not read_text: keep the file's own line endings in the diff
    return path.read_bytes().decode("utf-8", errors="replace").splitlines(True)


def _diff(left: Path, right: Path, rel: str) -> str:
    lines = difflib.unified_diff(
        _text(left), _text(right), fromfile=f"a/{rel}", tofile=f"b/{rel}"
    )

    # a last line without a newline would otherwise run into the next one
    return "".join(line if line.endswith("\n") else line + "\n" for line in lines)


def _open_tabs(pairs: list[tuple[Path, Path]]) -> None:
    cursor = shutil.which("cursor")

    if cursor is None:
        print("Cursor is not on PATH; review the diff printed above instead.")
        return

    for left, right in pairs:
        subprocess.run(
            [cursor, "--reuse-window", "--diff", str(left), str(right)], check=False
        )

    print(f"Opened {len(pairs)} diff tab(s) in Cursor (left: old, right: new).")


def start(name: str, files: list[str]) -> None:
    if not files:
        sys.exit("start needs at least one file")

    stage = _stage(name)

    if stage.exists():
        shutil.rmtree(stage)  # a restarted change begins from the current files

    manifest: dict[str, bool] = {}

    for file in files:
        real = (PROJECT / file).resolve()

        if not real.is_relative_to(PROJECT):
            sys.exit(f"{file} is outside the project")

        rel = real.relative_to(PROJECT).as_posix()
        is_new = not real.exists()
        content = b"" if is_new else real.read_bytes()

        for copy in _copies(name, rel):
            copy.parent.mkdir(parents=True, exist_ok=True)
            copy.write_bytes(content)

        manifest[rel] = is_new

    (stage / "files.json").write_text(json.dumps(manifest), encoding="utf-8")
    print("Edit these proposed copies, never the real files:")

    for rel, is_new in manifest.items():
        print(f"  {_copies(name, rel)[1]}{'  (new file)' if is_new else ''}")


def check(name: str) -> None:
    proposed = [
        str(_copies(name, rel)[1]) for rel in _manifest(name) if rel.endswith(".py")
    ]

    if not proposed:
        print("No Python files in this change; nothing to check.")
        return

    config = str(PROJECT / "pyproject.toml")
    commands = [
        ["ruff", "check", "--config", config, *proposed],
        ["ruff", "format", "--check", "--config", config, *proposed],
        ["mypy", "--config-file", config, *proposed],
    ]
    failed = False

    for command in commands:
        # sys.executable is the project venv's Python (started via `uv run`),
        # so the tools run at the versions uv.lock pins
        result = subprocess.run(
            [sys.executable, "-m", *command],
            cwd=PROJECT,
            capture_output=True,
            text=True,
        )
        label = " ".join(command[:2])

        if result.returncode == 0:
            print(f"ok      {label}")
            continue

        failed = True
        print(f"FAILED  {label}\n{result.stdout}{result.stderr}")

    sys.exit(1 if failed else 0)


def show(name: str) -> None:
    pairs: list[tuple[Path, Path]] = []

    for rel in _manifest(name):
        before, proposed = _copies(name, rel)
        diff = _diff(before, proposed, rel)

        if not diff:
            print(f"(no change) {rel}")
            continue

        print(diff)
        pairs.append((before, proposed))

    _open_tabs(pairs)


def apply(name: str) -> None:
    manifest = _manifest(name)

    # check every file before writing any, so a refusal leaves nothing half-done
    for rel, is_new in manifest.items():
        real = PROJECT / rel
        before = _copies(name, rel)[0]
        created_meanwhile = is_new and real.exists()
        edited_meanwhile = not is_new and (
            not real.exists() or real.read_bytes() != before.read_bytes()
        )

        if created_meanwhile or edited_meanwhile:
            sys.exit(f"{rel} changed after `start`; nothing applied. Re-run start.")

    for rel in manifest:
        before, proposed = _copies(name, rel)

        if proposed.read_bytes() == before.read_bytes():
            print(f"unchanged  {rel}")
            continue

        real = PROJECT / rel
        real.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(proposed, real)
        is_exact = real.read_bytes() == proposed.read_bytes()
        print(f"{'applied   ' if is_exact else 'MISMATCH  '} {rel}")

        if not is_exact:
            sys.exit(f"{rel} does not match its approved proposal")


def final(name: str) -> None:
    pairs: list[tuple[Path, Path]] = []

    for rel in _manifest(name):
        committed = _stage(name) / "committed" / rel
        committed.parent.mkdir(parents=True, exist_ok=True)
        result = subprocess.run(
            ["git", "show", f"HEAD:{rel}"], cwd=PROJECT, capture_output=True
        )
        # a file that is new since the last commit is shown against an empty one
        committed.write_bytes(result.stdout if result.returncode == 0 else b"")
        diff = _diff(committed, PROJECT / rel, rel)

        if not diff:
            print(f"(same as last commit) {rel}")
            continue

        print(diff)
        pairs.append((committed, PROJECT / rel))

    _open_tabs(pairs)


def main() -> None:
    args = sys.argv[1:]

    if len(args) < 2:
        sys.exit(__doc__)

    command, name, files = args[0], args[1], args[2:]

    if command == "start":
        start(name, files)
        return

    handlers = {"check": check, "show": show, "apply": apply, "final": final}

    if command not in handlers:
        sys.exit(__doc__)

    handlers[command](name)


if __name__ == "__main__":
    main()
