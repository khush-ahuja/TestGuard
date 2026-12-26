"""Command line: `testguard --base origin/main` (or pipe a diff in with `--diff -`).

Exit codes: 0 fine or allowed, 1 tests got weaker, 2 the check could not run.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys

from .core import DEFAULT_TEST_GLOBS, analyze_diff

ALLOW_TRAILER = "testguard: allow"


class CheckError(Exception):
    """The check could not run, which must not look like a verdict about the tests."""


def git_diff(base: str, head: str) -> str:
    for ref in (base, head):
        if ref.startswith("-"):  # git would read it as an option, e.g. --output=file
            raise CheckError(f"not a git ref: {ref!r}")
    out = subprocess.run(["git", "diff", "--no-color", "-U0", f"{base}...{head}"], capture_output=True, text=True)
    if out.returncode:
        hint = " (in GitHub Actions, check out with fetch-depth: 0)" if os.getenv("GITHUB_ACTIONS") else ""
        raise CheckError(f"git diff {base}...{head} failed{hint}: {out.stderr.strip()}")
    return out.stdout


def commit_messages(base: str, head: str) -> str:
    out = subprocess.run(["git", "log", "--format=%B", f"{base}..{head}"],
                         capture_output=True, text=True, check=False)
    return out.stdout if out.returncode == 0 else ""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="testguard",
                                 description="Fail CI when a change deletes, skips or weakens tests.")
    ap.add_argument("--base", default="origin/main", help="base ref to diff against (default origin/main)")
    ap.add_argument("--head", default="HEAD", help="head ref (default HEAD)")
    ap.add_argument("--diff", help="read a unified diff from this file instead of git ('-' for stdin)")
    ap.add_argument("--glob", action="append", help="extra test-file glob (repeatable)")
    ap.add_argument("--max-assert-drop", type=int, default=0,
                    help="allowed net loss of assertions per file (default 0)")
    ap.add_argument("--allow", action="store_true", help="report but never fail")
    ap.add_argument("--no-trailer", action="store_true",
                    help=f"ignore '{ALLOW_TRAILER}' in commit messages, which the author of the change controls")
    ap.add_argument("--report", help="also write the markdown report to this path")
    a = ap.parse_args(argv)
    try:
        return _check(a)
    except (CheckError, OSError) as e:
        print(f"testguard: error: {e}", file=sys.stderr)
        return 2


def _check(a) -> int:
    if a.diff:
        if a.diff == "-":
            text = sys.stdin.read()
        else:
            with open(a.diff, encoding="utf-8") as fh:
                text = fh.read()
        messages = ""
    else:
        text = git_diff(a.base, a.head)
        messages = commit_messages(a.base, a.head)

    globs = DEFAULT_TEST_GLOBS + tuple(a.glob or ())
    report = analyze_diff(text, globs=globs, max_assert_drop=a.max_assert_drop)
    md = report.to_markdown()
    print(md)
    if a.report:
        with open(a.report, "w", encoding="utf-8") as fh:
            fh.write(md + "\n")
    summary = os.getenv("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(md + "\n")

    allowed = a.allow or (not a.no_trailer and ALLOW_TRAILER in messages.lower())
    if not report.ok and allowed:
        print("\nAllowed: findings reported, not failing.")
        return 0
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
