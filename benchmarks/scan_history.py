"""Run TestGuard over each non-merge commit (parent..commit) of a repo's main history."""
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from testguard import analyze_diff  # noqa: E402


def run(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=True).stdout


def scan(repo, n):
    shas = run(repo, "log", "--no-merges", "--format=%H", f"-n{n}").split()
    rows = []
    for sha in shas:
        d = run(repo, "diff", "--no-color", "-U0", f"{sha}^", sha)
        r = analyze_diff(d)
        if not r.stats:
            continue
        subj = run(repo, "log", "-1", "--format=%s", sha).strip()
        rows.append({"sha": sha[:9], "subject": subj[:90], "flagged": not r.ok,
                     "kinds": sorted({f.kind for f in r.findings})})
    return len(shas), rows


if __name__ == "__main__":
    out = {}
    for repo in sys.argv[2:]:
        total, rows = scan(repo, int(sys.argv[1]))
        out[repo] = {"commits": total, "touching_tests": len(rows),
                     "flagged": [x for x in rows if x["flagged"]]}
    print(json.dumps(out, indent=1))
