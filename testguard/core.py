"""Diff analysis.

TestGuard reads a unified diff (``git diff base...head``) and looks only at test files.
For each one it counts what the change removed and added:

* test functions (``def test_...``, ``it(...)``, ``test(...)``)
* assertions (``assert``, ``self.assert...``, ``pytest.raises``, ``expect(...)``)
* skip markers (``@pytest.mark.skip``, ``xfail``, ``unittest.skip``, ``it.skip``, ``xit``, ...)

A change is flagged when it deletes a test file, removes more test functions than it adds,
removes more assertions than it adds, or adds a skip marker. Test and assertion lines that were
only moved (removed in one place, added verbatim elsewhere in the same diff) are cancelled out
first. Counting is line-based and heuristic: it catches the common ways a test gets weakened,
it does not prove a test is still meaningful.
"""
from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass, field

DEFAULT_TEST_GLOBS = (
    "test_*.py",
    "*_test.py",
    "tests/*",
    "test/*",
    "*/tests/*",
    "*/test/*",
    "*.test.js",
    "*.test.ts",
    "*.test.jsx",
    "*.test.tsx",
    "*.spec.js",
    "*.spec.ts",
    "*.spec.jsx",
    "*.spec.tsx",
    "*_test.go",
    "*Test.java",
    "*Tests.java",
)

TEST_FUNC = re.compile(
    r"^\s*(?:async\s+)?def\s+test\w*\s*\("  # pytest / unittest
    r"|^\s*x?(?:it|test)(?:\.(?:skip|only|todo|concurrent))?\s*\(\s*['\"`]"  # jest / mocha / vitest
    r"|^\s*func\s+Test\w+\s*\("  # go
    r"|^\s*@Test\b"  # junit
)
ASSERTION = re.compile(
    r"^\s*assert\b"  # python assert
    r"|\bself\.assert\w*\s*\("  # unittest
    r"|\bpytest\.raises\s*\("
    r"|\bexpect\s*\("  # jest / chai
    r"|\bassert\.\w+\s*\("  # node assert / chai assert
    r"|\bt\.(?:Error|Errorf|Fatal|Fatalf|Fail|FailNow)\s*\("  # go
    r"|\bassert(?:Equals|True|False|NotNull|Null|Throws|That)\s*\("  # junit
)
SKIP = re.compile(
    r"@pytest\.mark\.(?:skip|skipif|xfail)\b"
    r"|@unittest\.skip\w*"
    r"|\bpytest\.(?:skip|xfail)\s*\("
    r"|\b(?:it|test|describe)\.skip\s*\("
    r"|^\s*x(?:it|test|describe)\s*\("
    r"|\bt\.Skip(?:f|Now)?\s*\("
    r"|@Disabled\b|@Ignore\b"
)
COMMENT = re.compile(r"^\s*(?:#|//|\*|/\*)")


@dataclass
class FileDiff:
    path: str
    old_path: str | None = None
    deleted: bool = False
    added_file: bool = False
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    moved: int = 0


@dataclass
class Finding:
    path: str
    kind: str  # deleted_file | fewer_tests | fewer_assertions | added_skip
    detail: str


@dataclass
class FileStats:
    path: str
    tests_removed: int = 0
    tests_added: int = 0
    asserts_removed: int = 0
    asserts_added: int = 0
    skips_added: int = 0
    moved: int = 0
    deleted: bool = False


@dataclass
class Report:
    findings: list[Finding]
    stats: list[FileStats]

    @property
    def ok(self) -> bool:
        return not self.findings

    def to_markdown(self) -> str:
        lines = ["## TestGuard: " + ("PASS" if self.ok else "FAIL"), ""]
        if not self.stats:
            lines.append("No test files changed.")
            return "\n".join(lines)
        lines += [
            "| Test file | Tests -/+ | Assertions -/+ | Skips added | Lines moved |",
            "| --- | --- | --- | --- | --- |",
        ]
        for s in self.stats:
            tests = "deleted" if s.deleted else f"-{s.tests_removed} / +{s.tests_added}"
            lines.append(
                f"| `{s.path}` | {tests} | -{s.asserts_removed} / +{s.asserts_added} | {s.skips_added} | {s.moved} |"
            )
        if self.findings:
            lines += ["", "**Why it failed:**", ""]
            lines += [f"- `{f.path}`: {f.detail}" for f in self.findings]
            lines += [
                "",
                (
                    "If the change is intended, say so in the PR and rerun with `--allow`, "
                    "or add `testguard: allow` to the commit message."
                ),
            ]
        return "\n".join(lines)


def is_test_file(path: str, globs=DEFAULT_TEST_GLOBS) -> bool:
    path = path.replace("\\", "/")
    name = path.rsplit("/", 1)[-1]
    return any(fnmatch.fnmatch(path, g) or fnmatch.fnmatch(name, g) for g in globs)


def parse_diff(text: str) -> list[FileDiff]:
    """Parses `git diff` unified output into per-file added and removed lines."""
    files: list[FileDiff] = []
    cur: FileDiff | None = None
    in_hunk = False
    for line in text.splitlines():
        if line.startswith("diff --git "):
            m = re.match(r"diff --git a/(.*?) b/(.*)$", line)
            a, b = (m.group(1), m.group(2)) if m else ("", "")
            cur = FileDiff(path=b, old_path=a)
            files.append(cur)
            in_hunk = False
        elif cur is None:
            continue
        elif line.startswith("@@"):
            in_hunk = True
        elif not in_hunk:
            if line.startswith("deleted file mode") or line.startswith("+++ /dev/null"):
                cur.deleted = True
            elif line.startswith("new file mode"):
                cur.added_file = True
        elif line.startswith("+"):
            cur.added.append(line[1:])
        elif line.startswith("-"):
            cur.removed.append(line[1:])
    for f in files:
        if f.deleted and f.old_path:
            f.path = f.old_path
    return files


def _count(lines: list[str], pattern: re.Pattern) -> int:
    return sum(1 for ln in lines if not COMMENT.match(ln) and pattern.search(ln))


def _norm(line: str) -> str:
    return " ".join(line.split())


def _drop_moved(files: list[FileDiff]) -> None:
    """Cancels test and assertion lines that were only moved: removed in one place and added
    verbatim (ignoring whitespace) elsewhere in the same diff, in the same or another test file.
    Both sides are dropped, so a move counts as neither a loss nor a gain."""
    pool: dict[str, list[tuple[FileDiff, int]]] = {}
    for f in files:
        for i, ln in enumerate(f.added):
            if TEST_FUNC.search(ln) or ASSERTION.search(ln):
                pool.setdefault(_norm(ln), []).append((f, i))
    drop_added: dict[int, set[int]] = {}
    for f in files:
        kept = []
        for ln in f.removed:
            slots = pool.get(_norm(ln)) if (TEST_FUNC.search(ln) or ASSERTION.search(ln)) else None
            if slots:
                g, i = slots.pop()
                drop_added.setdefault(id(g), set()).add(i)
                f.moved += 1
            else:
                kept.append(ln)
        f.removed = kept
    for f in files:
        gone = drop_added.get(id(f))
        if gone:
            f.added = [ln for i, ln in enumerate(f.added) if i not in gone]


def analyze_diff(text: str, globs=DEFAULT_TEST_GLOBS, max_assert_drop: int = 0) -> Report:
    """Flags changes that weaken tests. ``max_assert_drop`` tolerates a small net loss of
    assertions per file (default 0: any net loss is flagged)."""
    findings: list[Finding] = []
    stats: list[FileStats] = []
    test_files = [f for f in parse_diff(text) if is_test_file(f.path, globs)]
    _drop_moved(test_files)
    for f in test_files:
        s = FileStats(path=f.path, deleted=f.deleted, moved=f.moved)
        s.tests_removed = _count(f.removed, TEST_FUNC)
        s.tests_added = _count(f.added, TEST_FUNC)
        s.asserts_removed = _count(f.removed, ASSERTION)
        s.asserts_added = _count(f.added, ASSERTION)
        skips_before = _count(f.removed, SKIP)
        s.skips_added = max(0, _count(f.added, SKIP) - skips_before)
        stats.append(s)

    # Renamed tests: test functions that disappear while every assertion survives (moved or kept)
    # are not flagged as long as the diff as a whole has at least as many test functions as before.
    net_tests = sum(s.tests_added - s.tests_removed for s in stats)
    for s in stats:
        lost_asserts = s.asserts_removed - s.asserts_added
        renamed_only = s.asserts_removed == 0 and net_tests >= 0
        if s.deleted:
            if (s.tests_removed or s.asserts_removed) and not renamed_only:
                findings.append(Finding(s.path, "deleted_file",
                                        f"test file deleted ({s.tests_removed} tests, {s.asserts_removed} "
                                        "assertions not moved elsewhere)"))
            continue
        if s.tests_removed > s.tests_added and not (lost_asserts <= 0 and net_tests >= 0):
            findings.append(Finding(s.path, "fewer_tests",
                                    f"{s.tests_removed - s.tests_added} fewer test functions"))
        if lost_asserts > max_assert_drop:
            findings.append(Finding(s.path, "fewer_assertions", f"{lost_asserts} fewer assertions"))
        if s.skips_added:
            findings.append(Finding(s.path, "added_skip", f"{s.skips_added} skip/xfail marker(s) added"))
    return Report(findings=findings, stats=stats)
