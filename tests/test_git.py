"""End to end: a real git repo, a base commit and a change that weakens a test."""
import os
import subprocess
from pathlib import Path

from testguard.cli import main

TEST_V1 = '''def test_refund_window():
    assert refund_days("standard") == 30


def test_cancelled_payment_retry():
    assert next_step(cancelled=True) == "retry"
'''

TEST_WEAKENED = '''import pytest


def test_refund_window():
    assert refund_days("standard") == 30


@pytest.mark.skip(reason="flaky")
def test_cancelled_payment_retry():
    pass
'''


def git(cwd, *args):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True, env=env).stdout


def make_repo(tmp_path, change, message):
    git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_pay.py").write_text(TEST_V1)
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-q", "-m", "base")
    git(tmp_path, "checkout", "-q", "-b", "feature")
    (tmp_path / "tests" / "test_pay.py").write_text(change)
    git(tmp_path, "commit", "-q", "-am", message)


def test_weakened_test_fails_ci(tmp_path, monkeypatch):
    make_repo(tmp_path, TEST_WEAKENED, "fix flaky test")
    monkeypatch.chdir(tmp_path)
    assert main(["--base", "main"]) == 1


def test_commit_trailer_allows(tmp_path, monkeypatch):
    make_repo(tmp_path, TEST_WEAKENED, "quarantine flaky test\n\ntestguard: allow")
    monkeypatch.chdir(tmp_path)
    assert main(["--base", "main"]) == 0


def test_strengthened_test_passes(tmp_path, monkeypatch):
    extra = '\n\ndef test_partial_refund():\n    assert refund_days("partial") == 14\n'
    make_repo(tmp_path, TEST_V1 + extra, "add test")
    monkeypatch.chdir(tmp_path)
    assert main(["--base", "main"]) == 0


def test_trailer_can_be_ignored_but_an_explicit_allow_still_works(tmp_path, monkeypatch):
    make_repo(tmp_path, TEST_WEAKENED, "fix tests\n\ntestguard: allow")
    monkeypatch.chdir(tmp_path)
    assert main(["--base", "main", "--no-trailer"]) == 1  # the author can't approve their own change
    assert main(["--base", "main", "--no-trailer", "--allow"]) == 0


def test_a_check_that_cannot_run_exits_2(tmp_path, monkeypatch, capsys):
    make_repo(tmp_path, TEST_V1 + "\n", "no-op")
    monkeypatch.chdir(tmp_path)
    assert main(["--base", "no-such-branch"]) == 2
    assert "failed" in capsys.readouterr().err
    assert main(["--diff", "missing.diff"]) == 2


def test_a_ref_that_looks_like_an_option_is_refused(tmp_path, monkeypatch):
    make_repo(tmp_path, TEST_V1 + "\n", "no-op")
    monkeypatch.chdir(tmp_path)
    assert main(["--base=--output=stolen.txt"]) == 2
    assert [p.name for p in tmp_path.iterdir() if "stolen" in p.name] == []


def test_action_never_pastes_inputs_into_the_script():
    text = (Path(__file__).resolve().parent.parent / "action.yml").read_text()
    scripts = [line for line in text.splitlines() if "${{" in line and ("run:" in line or "testguard --" in line)]
    assert scripts == []
