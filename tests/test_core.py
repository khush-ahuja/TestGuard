from testguard import analyze_diff, parse_diff
from testguard.cli import main


def diff(path, removed=(), added=(), deleted=False, new=False):
    head = [f"diff --git a/{path} b/{path}"]
    if deleted:
        head += ["deleted file mode 100644", f"--- a/{path}", "+++ /dev/null"]
    elif new:
        head += ["new file mode 100644", "--- /dev/null", f"+++ b/{path}"]
    else:
        head += [f"--- a/{path}", f"+++ b/{path}"]
    body = ["@@ -1 +1 @@"] + [f"-{x}" for x in removed] + [f"+{x}" for x in added]
    return "\n".join(head + body) + "\n"


def kinds(report):
    return sorted(f.kind for f in report.findings)


def test_non_test_files_are_ignored():
    r = analyze_diff(diff("src/app.py", removed=["assert x == 1", "def test_a():"]))
    assert r.ok and r.stats == []


def test_deleted_test_file_fails():
    r = analyze_diff(diff("tests/test_pay.py", removed=["def test_refund():", "    assert ok"], deleted=True))
    assert kinds(r) == ["deleted_file"]
    assert r.findings[0].path == "tests/test_pay.py"


def test_removed_assertion_fails():
    r = analyze_diff(diff("tests/test_pay.py", removed=["    assert total == 30"]))
    assert kinds(r) == ["fewer_assertions"]


def test_rewritten_assertion_passes():
    r = analyze_diff(diff("tests/test_pay.py", removed=["    assert total == 14"], added=["    assert total == 30"]))
    assert r.ok


def test_removed_test_function_fails():
    r = analyze_diff(diff("tests/test_pay.py", removed=["def test_cancelled_payment():", "    assert flow == 'retry'"]))
    assert kinds(r) == ["fewer_assertions", "fewer_tests"]


def test_added_skip_fails():
    r = analyze_diff(diff("tests/test_pay.py", added=["@pytest.mark.skip(reason='flaky')"]))
    assert kinds(r) == ["added_skip"]


def test_moved_skip_is_not_new():
    r = analyze_diff(diff("tests/test_pay.py", removed=["@pytest.mark.skip"], added=["@pytest.mark.skip"]))
    assert r.ok


def test_new_tests_pass():
    r = analyze_diff(diff("tests/test_new.py", added=["def test_x():", "    assert 1"], new=True))
    assert r.ok and r.stats[0].tests_added == 1


def test_jest_patterns():
    d = diff("src/pay.test.ts", removed=["it('refunds', () => {", "  expect(total).toBe(30)"],
             added=["it.skip('refunds', () => {"])
    assert kinds(analyze_diff(d)) == ["added_skip", "fewer_assertions"]


def test_unittest_and_go_patterns():
    py = diff("tests/test_u.py", removed=["        self.assertEqual(a, b)"])
    go = diff("pay/pay_test.go", removed=['    t.Errorf("got %d", n)'], added=["    t.Skip()"])
    assert kinds(analyze_diff(py)) == ["fewer_assertions"]
    assert kinds(analyze_diff(go)) == ["added_skip", "fewer_assertions"]


def test_commented_out_assertion_counts_as_removed():
    r = analyze_diff(diff("tests/test_pay.py", removed=["    assert total == 30"], added=["    # assert total == 30"]))
    assert kinds(r) == ["fewer_assertions"]


def test_max_assert_drop_tolerance():
    d = diff("tests/test_pay.py", removed=["    assert a", "    assert b"], added=["    assert c"])
    assert kinds(analyze_diff(d)) == ["fewer_assertions"]
    assert analyze_diff(d, max_assert_drop=1).ok


def test_parse_diff_handles_multiple_files():
    text = diff("a.py", added=["x"]) + diff("tests/test_b.py", removed=["assert y"])
    files = parse_diff(text)
    assert [f.path for f in files] == ["a.py", "tests/test_b.py"]


def test_markdown_report():
    r = analyze_diff(diff("tests/test_pay.py", removed=["    assert total == 30"]))
    md = r.to_markdown()
    assert "FAIL" in md and "tests/test_pay.py" in md and "1 fewer assertions" in md


def test_cli_exit_codes(tmp_path):
    bad = tmp_path / "bad.diff"
    bad.write_text(diff("tests/test_pay.py", removed=["    assert total == 30"]))
    good = tmp_path / "good.diff"
    good.write_text(diff("src/app.py", added=["x = 1"]))
    assert main(["--diff", str(bad)]) == 1
    assert main(["--diff", str(bad), "--allow"]) == 0
    assert main(["--diff", str(good)]) == 0


def test_tests_moved_between_files_pass():
    body = ["def test_refund():", "    assert total == 30"]
    d = diff("tests/test_old.py", removed=body, deleted=True) + diff("tests/test_new.py", added=body, new=True)
    r = analyze_diff(d)
    assert r.ok
    assert sum(s.moved for s in r.stats) == 2


def test_partial_move_still_flags_the_lost_part():
    d = (diff("tests/test_old.py", removed=["def test_a():", "    assert a", "def test_b():", "    assert b"],
              deleted=True)
         + diff("tests/test_new.py", added=["def test_a():", "    assert a"], new=True))
    r = analyze_diff(d)
    assert kinds(r) == ["deleted_file"]
    assert "1 tests, 1 assertions" in r.findings[0].detail


def test_move_does_not_mask_a_removal_elsewhere():
    d = (diff("tests/test_a.py", removed=["    assert x"])
         + diff("tests/test_b.py", removed=["    assert y"], added=["    assert x"]))
    r = analyze_diff(d)
    assert kinds(r) == ["fewer_assertions"]
    assert r.findings[0].path == "tests/test_b.py"


def test_renamed_tests_with_all_assertions_moved_pass():
    old = ["def test_urlparse_host():", "    assert url.host == 'a'"]
    new = ["def test_url_host():", "    assert url.host == 'a'"]
    d = diff("tests/test_urlparse.py", removed=old, deleted=True) + diff("tests/test_url.py", added=new)
    assert analyze_diff(d).ok


def test_rename_without_replacement_still_flags():
    d = diff("tests/test_a.py", removed=["def test_one():", "    check()"])
    assert kinds(analyze_diff(d)) == ["fewer_tests"]


def test_content_lines_that_look_like_headers_are_kept():
    d = diff("tests/test_sql.py", removed=["-- comment", "    assert rows == 3"])
    files = parse_diff(d)
    assert files[0].removed == ["-- comment", "    assert rows == 3"]
