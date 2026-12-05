"""Tests for scripts/tested_tree.py. Run: python3 -m unittest discover tests"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import tested_tree as t

OK = [{"context": "ci / test (pull_request)", "status": "success"},
      {"context": "ci / gate (pull_request)", "status": "success"}]


def run(tree, cands, trees, statuses, workflow="ci"):
    return t.decide(tree, cands, trees.get, lambda sha: statuses[sha], workflow)


class Decide(unittest.TestCase):
    def test_same_tree_and_green_skips(self):
        self.assertEqual(run("T", ["pr"], {"pr": "T"}, {"pr": OK}), "pr")

    def test_different_tree_must_not_skip(self):  # the PR was stale: main is a tree nobody tested
        self.assertIsNone(run("T2", ["pr"], {"pr": "T"}, {"pr": OK}))

    def test_red_or_missing_status_must_not_skip(self):
        red = [{"context": "ci / test (pull_request)", "status": "failure"}]
        self.assertIsNone(run("T", ["pr"], {"pr": "T"}, {"pr": red}))
        self.assertIsNone(run("T", ["pr"], {"pr": "T"}, {"pr": []}))

    def test_push_status_alone_is_no_pull_request_run(self):
        push = [{"context": "ci / test (push)", "status": "success"}]
        self.assertIsNone(run("T", ["c"], {"c": "T"}, {"c": push}))

    def test_other_workflow_does_not_count(self):
        other = [{"context": "Security / Secret scan (pull_request)", "status": "success"}]
        self.assertIsNone(run("T", ["c"], {"c": "T"}, {"c": other}))

    def test_skipped_release_jobs_are_fine_pending_is_not(self):
        self.assertTrue(t.green([*OK, {"context": "ci / e2e (pull_request)", "status": "skipped"}], "ci"))
        self.assertFalse(t.green([*OK, {"context": "ci / e2e (pull_request)", "status": "pending"}], "ci"))

    def test_unknown_tree_must_not_skip(self):
        self.assertIsNone(run("T", ["pr"], {}, {"pr": OK}))

    def test_later_candidate_is_found(self):
        self.assertEqual(run("T", ["a", "b"], {"a": "X", "b": "T"}, {"a": OK, "b": OK}), "b")


if __name__ == "__main__":
    unittest.main()
