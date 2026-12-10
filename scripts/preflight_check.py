#!/usr/bin/env python3
"""Check the skill package before it is handed to the platform.

The platform validates the resource tree *before* it ever starts a sandbox run.
A package that carries a dotfile or a JSONL file is rejected outright and never
graded, which costs a submission attempt even though no score is recorded.

This script applies the same rule locally so that mistake cannot happen twice.

Accepted: .md .json .py .txt  (plus the documented limits: <=50 files, <=500 KB
each, <=2 MB total, no symlinks).

Usage:
  preflight_check.py [--dir .]
Exit codes: 0 clean, 5 at least one problem, 2 bad arguments.
"""

from __future__ import annotations

import argparse
import os
import sys

ALLOWED_EXT = {".md", ".json", ".py", ".txt"}
MAX_FILES = 50
MAX_FILE_BYTES = 500 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024
SKIP_DIRS = {".git", "__pycache__", ".venv", "venv"}
# a git worktree keeps a .git *file* next to a normal .git directory; neither is a
# skill resource, and the platform skips both
SKIP_NAMES = {".git"}


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Apply the platform's Skill resource rules to a local directory.",
        epilog="Example: python3 scripts/preflight_check.py --dir /app/submission",
    )
    ap.add_argument("--dir", default=".", help="directory to check (default: the current one)")
    args = ap.parse_args()

    root = os.path.abspath(args.dir)
    if not os.path.isdir(root):
        print(f"FAIL not a directory: {root}", file=sys.stderr)
        sys.exit(2)

    files, problems = [], []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in sorted(filenames):
            if name in SKIP_NAMES:
                continue
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            if os.path.islink(full):
                problems.append(f"symlink is not allowed: {rel}")
                continue
            size = os.path.getsize(full)
            files.append((rel, size))
            if name.startswith("."):
                problems.append(f"dotfile is not an accepted resource: {rel}")
            ext = os.path.splitext(name)[1].lower()
            if ext not in ALLOWED_EXT:
                problems.append(f"{ext or '(no extension)'} is not an accepted resource: {rel}")
            if size > MAX_FILE_BYTES:
                problems.append(f"over 500 KB ({size} bytes): {rel}")

    total = sum(size for _, size in files)
    if len(files) > MAX_FILES:
        problems.append(f"more than {MAX_FILES} files: {len(files)}")
    if total > MAX_TOTAL_BYTES:
        problems.append(f"more than 2 MB in total: {total / 1048576:.2f} MB")

    print(f"checked {root}", file=sys.stderr)
    print(f"  files: {len(files)}  total: {total / 1024:.1f} KB", file=sys.stderr)
    if problems:
        print(f"  {len(problems)} problem(s):", file=sys.stderr)
        for item in problems:
            print(f"    - {item}", file=sys.stderr)
        print("  fix these before submitting: a rejected package is never graded", file=sys.stderr)
        sys.exit(5)
    print("  OK: every file is an accepted resource and inside the size limits", file=sys.stderr)


if __name__ == "__main__":
    main()
