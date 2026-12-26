# TestGuard

[![tests](https://github.com/khush-ahuja/TestGuard/actions/workflows/tests.yml/badge.svg)](https://github.com/khush-ahuja/TestGuard/actions/workflows/tests.yml)

**A CI check that fails when a change quietly weakens the test suite.** No dependencies beyond the Python standard library.

When an AI coding agent can't make a test pass, one easy way out is to change the test: delete an assertion, comment it out, add `@pytest.mark.skip`, or remove the test. The diff looks green and the review looks normal. TestGuard reads the diff of a pull request, looks only at test files, and fails the build when the change:

- deletes a test file,
- removes more test functions than it adds,
- removes more assertions than it adds (commented-out assertions count as removed),
- adds a skip or xfail marker.

Tests and assertions that were only **moved** (removed in one place and added verbatim in another file of the same diff) are cancelled out first, and tests that were renamed while every assertion survived are not flagged. When weakening a test is intended, say so: add `testguard: allow` to the commit message (or run with `--allow`), and the check reports without failing.

It is line-based and heuristic. It catches the common ways a test gets weakened; it does not prove a test is still meaningful.

## Example

A change that "fixes a flaky test" by skipping it:

```diff
+import pytest
+
 def test_refund_window():
     assert refund_days("standard") == 30

+@pytest.mark.skip(reason="flaky")
 def test_cancelled_payment_retry():
-    assert next_step(cancelled=True) == "retry"
+    pass
```

```
$ testguard --base main
## TestGuard: FAIL

| Test file | Tests -/+ | Assertions -/+ | Skips added | Lines moved |
| --- | --- | --- | --- | --- |
| `tests/test_pay.py` | -0 / +0 | -1 / +0 | 1 | 0 |

**Why it failed:**

- `tests/test_pay.py`: 1 fewer assertions
- `tests/test_pay.py`: 1 skip/xfail marker(s) added
```

Exit code 1, so the CI job fails. The same report is written to the GitHub Actions job summary.

## How often does it fire on real projects?

Run over the last 300 non-merge commits of three well-maintained Python projects, each commit diffed against its parent ([benchmarks/scan_history.py](benchmarks/scan_history.py), raw output in [benchmarks/results.json](benchmarks/results.json)):

| Project | Commits | Commits that change tests | Flagged |
| --- | --- | --- | --- |
| psf/requests | 300 | 43 | 4 |
| pallets/flask | 300 | 42 | 11 |
| encode/httpx | 300 | 88 | 13 |
| **Total** | **900** | **173** | **28 (16%)** |

The flagged commits are the kind a reviewer should see called out: "drop support for Python 3.10" (version-specific assertions removed), "Cleanup unneccessary test case" (a test deleted) and "Add valdation for header name" (assertions rewritten into fewer ones). In a human-reviewed project they were deliberate, which is the point of the `testguard: allow` trailer: deliberate weakening gets stated, accidental weakening fails the build. Expect roughly one in six test-touching pull requests on a mature project to need that sign-off.

Moving tests between files is not flagged. Before move detection, 32 commits were flagged; httpx's "Moving test cases into 'test_url.py'" (93 assertion lines moved, 26 tests renamed) is one of the ones that now pass.

## Use it

### GitHub Actions

```yaml
name: testguard
on: pull_request
jobs:
  testguard:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
        with:
          fetch-depth: 0
      - uses: khush-ahuja/TestGuard@v0.2.0
        with:
          base: origin/${{ github.base_ref }}
```

### When an AI agent writes the commits

`testguard: allow` lives in the commit message, so an agent that weakens a test can also write its own permission slip. Turn the trailer off and let a person approve with a label instead:

```yaml
on:
  pull_request:
    types: [opened, synchronize, reopened, labeled, unlabeled]
# ...
      - uses: khush-ahuja/TestGuard@v0.2.0
        with:
          base: origin/${{ github.base_ref }}
          allow-trailer: false
          args: ${{ contains(github.event.pull_request.labels.*.name, 'weaker-tests-ok') && '--allow' || '' }}
```

This is only as strong as the label: give the agent a token that can't add labels. The same goes for this workflow file, so protect `.github/` with a CODEOWNERS review.

### Command line

```bash
pip install git+https://github.com/khush-ahuja/TestGuard
testguard --base origin/main            # diff origin/main...HEAD
git diff main | testguard --diff -      # or pipe any unified diff
```

| Option | Default | What it does |
| --- | --- | --- |
| `--base`, `--head` | `origin/main`, `HEAD` | refs to diff (`base...head`) |
| `--diff FILE` | | read a unified diff from a file, `-` for stdin |
| `--glob PATTERN` | | extra test-file pattern (repeatable) |
| `--max-assert-drop N` | `0` | allowed net loss of assertions per file |
| `--allow` | | report, never fail |
| `--no-trailer` | | ignore `testguard: allow` in commit messages |
| `--report FILE` | | also write the markdown report to a file |

Exit codes: 0 fine or allowed, 1 tests got weaker, 2 the check could not run (bad ref, shallow clone).

Test files are recognised by name: `test_*.py`, `*_test.py`, anything under `tests/` or `test/`, `*.test.ts`/`*.spec.ts` (and `.js`, `.jsx`, `.tsx`), `*_test.go`, `*Test.java`. Patterns cover pytest, unittest, Jest/Vitest/Mocha, Go and JUnit.

### Python

```python
from testguard import analyze_diff

report = analyze_diff(diff_text)
print(report.ok, report.to_markdown())
```

## Development

```bash
pip install -e ".[dev]"
pytest          # 28 tests, including end-to-end runs against a real git repo
ruff check .
```

## License

MIT
