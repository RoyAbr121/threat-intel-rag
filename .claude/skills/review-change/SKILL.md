---
name: review-change
description: Use before creating or changing any file in the threat-intel-rag repository (code, tests, config, docs). Stages the change outside the repo, shows the developer the complete diff in chat and as Cursor diff tabs, and applies it only after the developer approves. Not for commits or pushes, which happen only on a separate request.
---

# Review a change before it is applied

The developer reviews every change in this repository before it is applied. They
see the whole change first, approve it, and only then does it reach the
repository. This skill is that procedure. `review.py` (next to this file) does
the mechanical steps; run it as:

```bash
uv run python .claude/skills/review-change/review.py <subcommand> <name> [files]
```

`<name>` is a short label for the change, such as `fix-stale-backlog-note`.

## Procedure

0. **Say the tier out loud** (routine or full step, per CLAUDE.md).
1. **Stage.** `start <name> <file>...` with every file the change will touch,
   including new ones. It prints the proposed copies to edit.
2. **Write the change into the proposed copies only**, with the Read, Edit and
   Write tools. Never edit the real files, and never use sed or inline scripts
   to change text: shell escaping has silently garbled edits in this repo before.
   A file you discover later needs changing: run `start` again with the full list.
3. **Check.** `check <name>` runs ruff and mypy on the proposed Python files.
   Fix the proposals until clean.
4. **Show.** `show <name>` prints the diff and opens one Cursor diff tab per
   file. Then write a short summary: what changes, why, and any open decision.
   **Stop and wait for the developer.**
5. **Revise** if asked: edit the proposed copies, then `show` again.
6. **Apply** only after approval: `apply <name>`. It refuses if a real file
   changed since `start`, and confirms each applied file matches its proposal
   byte for byte. Then run the full checks:
   ```bash
   uv run ruff check src/ tests/ evals/ .claude/hooks/ .claude/skills/
   uv run ruff format --check src/ tests/ evals/ .claude/hooks/ .claude/skills/
   uv run mypy src/ tests/ evals/ .claude/hooks/ .claude/skills/
   uv run pytest -q
   ```
   If anything fails, report it and walk through the diagnosis with the
   developer. Do not quietly fix it: a fix is a new change to review.
7. **Final view.** `final <name>` opens Cursor diffs of the last committed
   version against each applied file. Give a short report.

## Standing rules

- **Never commit or push** as part of a change. That is a separate request.
- **Call out every deviation** from the approved diff, however small.
- **Decisions belong to the developer.** Anything the approved plan did not
  settle (a design choice, an unexpected failure) stops work and is asked.
- Proposed Python files can be linted and type-checked before `apply`, but the
  tests only run against the real files after it. Say so when that matters.
