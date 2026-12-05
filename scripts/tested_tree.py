#!/usr/bin/env python3
"""Was this tree already tested green on a pull request? (repo-kit, CI standard "Skip the second run")

Run as the first job of a CI workflow on `push` to the default branch. It prints and writes
`tested=true` to $GITHUB_OUTPUT only when the pushed commit has the same git tree as a pull
request head whose `<workflow> / ... (pull_request)` commit statuses are all green (success or
skipped, at least one success). The heavy jobs then use `if: needs.gate.outputs.tested != 'true'`.
Every other case, including any error, is `tested=false`: the tests run (fail safe).

Candidates for the pull request head: second parent (merge commit), the commit itself
(fast-forward) and the head of pull request `(#N)` named in the subject (squash).
Needs: git history of depth 2 and the env of Forgejo/Gitea/GitHub Actions
(GITHUB_API_URL, GITHUB_REPOSITORY, GITHUB_TOKEN, GITHUB_WORKFLOW, GITHUB_EVENT_NAME). Standard library only.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import urllib.request

OK = ("success", "skipped")


def green(statuses: list[dict], workflow: str) -> bool:
    pr = [s["status"] for s in statuses
          if s["context"].startswith(workflow + " / ") and s["context"].endswith(" (pull_request)")]
    return "success" in pr and all(s in OK for s in pr)


def decide(tree: str, candidates: list[str], tree_of, statuses_of, workflow: str) -> str | None:
    """The first candidate with the same tree and green PR statuses, else None."""
    for sha in candidates:
        if tree_of(sha) == tree and green(statuses_of(sha), workflow):
            return sha
    return None


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout.strip()


def tree_of(sha: str) -> str | None:
    for fetch in (False, True):
        try:
            if fetch:
                git("fetch", "-q", "--depth=1", "origin", sha)
            return git("rev-parse", f"{sha}^{{tree}}")
        except subprocess.CalledProcessError:
            continue
    return None


def api(path: str):
    req = urllib.request.Request(os.environ["GITHUB_API_URL"] + "/repos/" + os.environ["GITHUB_REPOSITORY"] + path,
                                 headers={"Authorization": "token " + os.environ["GITHUB_TOKEN"]})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def candidates() -> list[str]:
    parents = git("rev-list", "--parents", "-n1", "HEAD").split()[1:]
    out = [parents[1]] if len(parents) > 1 else []
    out.append(git("rev-parse", "HEAD"))
    m = re.search(r"\(#(\d+)\)\s*$", git("log", "-1", "--format=%s"))
    if m:
        out.append(api(f"/pulls/{m.group(1)}")["head"]["sha"])
    return out


def main() -> None:
    tested, why = False, "not a push"
    if os.environ.get("GITHUB_EVENT_NAME") == "push":
        try:
            hit = decide(git("rev-parse", "HEAD^{tree}"), candidates(), tree_of,
                         lambda sha: api(f"/commits/{sha}/status")["statuses"], os.environ["GITHUB_WORKFLOW"])
            tested, why = hit is not None, f"green pull request run on tree of {hit}" if hit else "no green pull request run on this tree"
        except Exception as e:  # fail safe: any doubt means the tests run
            why = f"cannot tell ({type(e).__name__}: {e})"
    print(f"tested={str(tested).lower()}: {why}")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"tested={str(tested).lower()}\n")


if __name__ == "__main__":
    main()
