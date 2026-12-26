"""Tests for scripts/pr_hygiene.py and scripts/kit.py. Run: python3 -m unittest discover tests"""
from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
HYGIENE = KIT / "scripts" / "pr_hygiene.py"
KITPY = KIT / "scripts" / "kit.py"

GOOD_ADR = """# ADR-0001: Record architecture decisions

- **Status:** Accepted
- **Date:** 2026-11-24

## Context

c

## Decision

d

## Consequences

e
"""
# kit.py resolves the stable commit from GitHub; tests stay offline with a fixed one (ADR-0011).
PINNED = "1" * 40
os.environ["REPO_KIT_SHA"] = PINNED
os.environ.pop("FORGEJO_API", None)   # no forge requests from tests
INDEX = "| [0001](0001-record-architecture-decisions.md) | Record | Accepted |\n"


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout


class Repo:
    """Temporary git repository with a base commit on main and a feature branch."""

    def __init__(self, files: dict[str, str] | None = None) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "config", "user.email", "t@example.invalid")
        git(self.root, "config", "user.name", "t")
        self.write({"README.md": "# r\n", "src/app.py": "x = 1\n", **(files or {})})
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "base")
        git(self.root, "checkout", "-qb", "feature")

    def write(self, files: dict[str, str]) -> None:
        for rel, content in files.items():
            p = self.root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")

    def commit(self, files: dict[str, str]) -> None:
        self.write(files)
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "change")

    def hygiene(self, labels: str = "", association: str = "", body: str | None = None,
                today: str = "2027-01-01") -> subprocess.CompletedProcess:
        args = [sys.executable, str(HYGIENE), "--base", "main", "--labels", labels,
                "--root", str(self.root), "--author-association", association, "--today", today]
        if body is not None:
            f = self.root.parent / f"{self.root.name}-body.md"
            f.write_text(body, encoding="utf-8")
            args += ["--body-file", str(f)]
        return subprocess.run(args, capture_output=True, text=True, check=False)


class HygieneTest(unittest.TestCase):
    def test_code_without_test_fails_and_label_waives(self) -> None:
        r = Repo()
        r.commit({"src/app.py": "x = 2\n"})
        res = r.hygiene()
        self.assertEqual(res.returncode, 1)
        self.assertIn("code changed without a test change", res.stdout)
        self.assertEqual(r.hygiene("no-test-change").returncode, 0)

    def test_code_with_test_passes(self) -> None:
        r = Repo()
        r.commit({"src/app.py": "x = 2\n", "tests/test_app.py": "assert True\n"})
        self.assertEqual(r.hygiene().returncode, 0, r.hygiene().stdout)

    def test_docs_only_change_needs_nothing(self) -> None:
        r = Repo({"CHANGELOG.md": "# Changelog\n"})
        r.commit({"README.md": "# r\n\nmore\n", "docs/x.md": "y\n"})
        self.assertEqual(r.hygiene().returncode, 0)

    def test_changelog_required_when_present(self) -> None:
        r = Repo({"CHANGELOG.md": "# Changelog\n"})
        r.commit({"src/app.py": "x = 2\n", "tests/test_app.py": "t\n"})
        res = r.hygiene()
        self.assertEqual(res.returncode, 1)
        self.assertIn("CHANGELOG.md", res.stdout)
        self.assertEqual(r.hygiene("skip-changelog").returncode, 0)
        r.commit({"CHANGELOG.md": "# Changelog\n\n- fix\n"})
        self.assertEqual(r.hygiene().returncode, 0)

    def test_changelog_none_in_config(self) -> None:
        r = Repo({"CHANGELOG.md": "# C\n", ".github/repo-kit.yml": "changelog: none\n"})
        r.commit({"src/app.py": "x = 2\n", "tests/test_app.py": "t\n"})
        self.assertEqual(r.hygiene().returncode, 0)

    def test_custom_test_paths(self) -> None:
        r = Repo({".github/repo-kit.yml": "test_paths:\n  - spec/**\n"})
        r.commit({"src/app.py": "x = 2\n", "tests/test_app.py": "t\n"})
        self.assertEqual(r.hygiene().returncode, 1)   # tests/ is not a test path here
        r.commit({"spec/app_check.rb": "t\n"})
        self.assertEqual(r.hygiene().returncode, 0)

    def test_deleting_code_needs_no_test(self) -> None:
        r = Repo({"src/old.py": "y\n"})
        git(r.root, "rm", "-q", "src/old.py")
        git(r.root, "commit", "-qm", "rm")
        self.assertEqual(r.hygiene().returncode, 0)

    def test_valid_adr_passes(self) -> None:
        r = Repo()
        r.commit({"docs/adr/README.md": INDEX, "docs/adr/0001-record-architecture-decisions.md": GOOD_ADR})
        self.assertEqual(r.hygiene().returncode, 0, r.hygiene().stdout)

    def test_adr_errors(self) -> None:
        cases = {
            "missing section": GOOD_ADR.replace("## Consequences\n", ""),
            "bad status": GOOD_ADR.replace("Accepted", "Maybe"),
            "bad date": GOOD_ADR.replace("2026-11-24", "24.11.2026"),
            "wrong title": GOOD_ADR.replace("# ADR-0001:", "# ADR-0002:"),
        }
        for why, text in cases.items():
            with self.subTest(why):
                r = Repo()
                r.commit({"docs/adr/README.md": INDEX, "docs/adr/0001-record-architecture-decisions.md": text})
                self.assertEqual(r.hygiene().returncode, 1, why)

    def test_adr_superseded_status_is_valid(self) -> None:
        r = Repo()
        r.commit({"docs/adr/README.md": INDEX, "docs/adr/0001-record-architecture-decisions.md":
                  GOOD_ADR.replace("Accepted", "Superseded by ADR-0002")})
        self.assertEqual(r.hygiene().returncode, 0, r.hygiene().stdout)

    def test_adr_not_in_index_and_duplicate_number(self) -> None:
        r = Repo()
        r.commit({"docs/adr/README.md": INDEX, "docs/adr/0001-record-architecture-decisions.md": GOOD_ADR,
                  "docs/adr/0001-other.md": GOOD_ADR})
        out = r.hygiene().stdout
        self.assertIn("also used by", out)
        self.assertIn("0001-other.md: not listed", out)

    def test_adr_bad_filename(self) -> None:
        r = Repo()
        r.commit({"docs/adr/README.md": INDEX, "docs/adr/0001-record-architecture-decisions.md": GOOD_ADR,
                  "docs/adr/My Decision.md": GOOD_ADR})
        self.assertIn("name must be", r.hygiene().stdout)

    def test_broken_link_in_changed_markdown(self) -> None:
        r = Repo({"docs/a.md": "a\n"})
        r.commit({"README.md": "[ok](docs/a.md) [web](https://x.invalid) [anchor](#a) [bad](docs/missing.md)\n"
                              "```\n[code](not/a/link.md)\n```\n"})
        res = r.hygiene()
        self.assertEqual(res.returncode, 1)
        self.assertIn("docs/missing.md", res.stdout)
        self.assertNotIn("not/a/link.md", res.stdout)
        self.assertNotIn("docs/a.md'", res.stdout)


class DependencyUpdateTest(unittest.TestCase):
    def test_labelled_dependency_update_needs_no_test_or_changelog(self) -> None:
        r = Repo({"CHANGELOG.md": "# C\n", "package.json": "{}\n"})
        r.commit({"package.json": '{"a": "2"}\n', "package-lock.json": "{}\n"})
        self.assertEqual(r.hygiene().returncode, 1)                  # without the label it is code
        self.assertEqual(r.hygiene("dependencies").returncode, 0)

    def test_renovate_config_is_not_code(self) -> None:
        r = Repo({"CHANGELOG.md": "# C\n"})
        r.commit({"renovate.json": "{}\n"})
        self.assertEqual(r.hygiene().returncode, 0, r.hygiene().stdout)

    def test_example_files_are_documentation_scanner_ignores_stay_code(self) -> None:
        r = Repo({"CHANGELOG.md": "# C\n"})
        r.commit({"docker-compose.example.yml": "services: {}\n", "config/app.example": "x\n"})
        self.assertEqual(r.hygiene().returncode, 0, r.hygiene().stdout)
        r.commit({".gitleaksignore": "abc:tests/x.py:generic-api-key:1\n"})
        self.assertEqual(r.hygiene().returncode, 1)          # maintainer decision 2026-11-25: needs a waiver
        self.assertEqual(r.hygiene("no-test-change,skip-changelog").returncode, 0)

    def test_label_does_not_cover_code(self) -> None:
        r = Repo({"package.json": "{}\n"})
        r.commit({"package.json": '{"a": "2"}\n', "src/app.py": "x = 3\n"})
        self.assertEqual(r.hygiene("dependencies").returncode, 1)

    def test_followup_that_only_reformats_keeps_the_exemption(self) -> None:   # #44 criterion 1
        r = Repo({"CHANGELOG.md": "# C\n", "package.json": "{}\n", "src/app.py": "f(a, b)\n"})
        r.commit({"package.json": '{"a": "2"}\n', "src/app.py": "f(\n    a,\n    b\n)\n"})
        self.assertEqual(r.hygiene().returncode, 1)                  # without the label it is code
        self.assertEqual(r.hygiene("dependencies").returncode, 0, r.hygiene("dependencies").stdout)

    def test_followup_that_only_edits_tool_config_keeps_the_exemption(self) -> None:   # #44 criterion 2
        r = Repo({"CHANGELOG.md": "# C\n", "package.json": "{}\n", "tsconfig.json": "{}\n"})
        r.commit({"package.json": '{"a": "2"}\n', "tsconfig.json": '{"compilerOptions": {"types": []}}\n'})
        self.assertEqual(r.hygiene().returncode, 1)
        self.assertEqual(r.hygiene("dependencies").returncode, 0, r.hygiene("dependencies").stdout)

    def test_followup_that_changes_behaviour_still_fails(self) -> None:   # #44 criterion 3
        r = Repo({"CHANGELOG.md": "# C\n", "package.json": "{}\n", "src/app.py": "f(a, b)\n"})
        r.commit({"package.json": '{"a": "2"}\n', "src/app.py": "f(a, c)\n"})
        self.assertEqual(r.hygiene("dependencies").returncode, 1)

    def test_followup_that_adds_a_new_source_file_still_fails(self) -> None:
        r = Repo({"CHANGELOG.md": "# C\n", "package.json": "{}\n"})
        r.commit({"package.json": '{"a": "2"}\n', "src/new.py": "\n"})
        self.assertEqual(r.hygiene("dependencies").returncode, 1)


CHANGELOG_BEFORE = """# Changelog

## [Unreleased]

### Fixed

- A fix.

## [1.2.0] - 2026-11-01

- Older.

[Unreleased]: https://example.invalid/compare/v1.2.0...HEAD
[1.2.0]: https://example.invalid/releases/tag/v1.2.0
"""
# Release pull request per docs/RELEASING.md: [Unreleased] content moves under a new version heading.
CHANGELOG_RELEASED = """# Changelog

## [Unreleased]

## [1.3.0] - 2026-11-25

### Fixed

- A fix.

## [1.2.0] - 2026-11-01

- Older.

[Unreleased]: https://example.invalid/compare/v1.3.0...HEAD
[1.3.0]: https://example.invalid/compare/v1.2.0...v1.3.0
[1.2.0]: https://example.invalid/releases/tag/v1.2.0
"""
PYPROJECT = '[project]\nname = "app"\nversion = "{v}"\ndependencies = [{deps}]\n'
PACKAGE = '{{\n  "name": "app",\n  "version": "{v}",\n  "dependencies": {{}}\n}}\n'
PACKAGE_LOCK = ('{{\n  "name": "app",\n  "version": "{v}",\n  "lockfileVersion": 3,\n  "packages": {{\n'
                '    "": {{"name": "app", "version": "{v}"}},\n'
                '    "node_modules/x": {{"version": "{dep}"}}\n  }}\n}}\n')
UV_LOCK = ('version = 1\n\n[[package]]\nname = "app"\nversion = "{v}"\nsource = {{ editable = "." }}\n\n'
           '[[package]]\nname = "x"\nversion = "{dep}"\nsource = {{ registry = "https://example.invalid" }}\n')


class ReleasePullRequestTest(unittest.TestCase):
    """A release pull request (docs/RELEASING.md) passes without waivers (#19)."""

    def python(self) -> Repo:
        return Repo({"CHANGELOG.md": CHANGELOG_BEFORE, "pyproject.toml": PYPROJECT.format(v="1.2.0", deps=""),
                     "uv.lock": UV_LOCK.format(v="1.2.0", dep="1.0")})

    def node(self) -> Repo:
        return Repo({"CHANGELOG.md": CHANGELOG_BEFORE, "package.json": PACKAGE.format(v="1.2.0"),
                     "package-lock.json": PACKAGE_LOCK.format(v="1.2.0", dep="1.0")})

    def test_python_release_passes_without_labels(self) -> None:
        r = self.python()
        r.commit({"CHANGELOG.md": CHANGELOG_RELEASED, "pyproject.toml": PYPROJECT.format(v="1.3.0", deps=""),
                  "uv.lock": UV_LOCK.format(v="1.3.0", dep="1.0")})
        res = r.hygiene()
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertIn("release pull request", res.stdout)

    def test_node_release_passes_without_labels(self) -> None:
        r = self.node()
        r.commit({"CHANGELOG.md": CHANGELOG_RELEASED, "package.json": PACKAGE.format(v="1.3.0"),
                  "package-lock.json": PACKAGE_LOCK.format(v="1.3.0", dep="1.0")})
        self.assertEqual(r.hygiene().returncode, 0, r.hygiene().stdout)

    def test_poetry_version_counts(self) -> None:
        poetry = '[tool.poetry]\nname = "app"\nversion = "{v}"\n'
        r = Repo({"CHANGELOG.md": CHANGELOG_BEFORE, "pyproject.toml": poetry.format(v="1.2.0")})
        r.commit({"CHANGELOG.md": CHANGELOG_RELEASED, "pyproject.toml": poetry.format(v="1.3.0")})
        self.assertEqual(r.hygiene().returncode, 0, r.hygiene().stdout)

    def test_home_assistant_manifest_release_passes(self) -> None:
        manifest = '{{\n  "domain": "app",\n  "requirements": [],\n  "version": "{v}"\n}}\n'
        r = Repo({"CHANGELOG.md": CHANGELOG_BEFORE, "pyproject.toml": PYPROJECT.format(v="1.2.0", deps=""),
                  "custom_components/app/manifest.json": manifest.format(v="1.2.0")})
        r.commit({"CHANGELOG.md": CHANGELOG_RELEASED, "pyproject.toml": PYPROJECT.format(v="1.3.0", deps=""),
                  "custom_components/app/manifest.json": manifest.format(v="1.3.0")})
        res = r.hygiene()
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertIn("release pull request", res.stdout)

    def test_manifest_json_with_other_change_is_no_release(self) -> None:
        manifest = '{{\n  "domain": "app",\n  "requirements": [{req}],\n  "version": "{v}"\n}}\n'
        r = Repo({"CHANGELOG.md": CHANGELOG_BEFORE,
                  "custom_components/app/manifest.json": manifest.format(req="", v="1.2.0")})
        r.commit({"CHANGELOG.md": CHANGELOG_RELEASED,
                  "custom_components/app/manifest.json": manifest.format(req='"x"', v="1.3.0")})
        self.assertIn("code changed without a test change", r.hygiene().stdout)

    XCODEGEN = ("name: App\ntargets:\n  App:\n    type: application\n    platform: {p}\n"
                "    info:\n      path: App/Info.plist\n      properties:\n"
                "        CFBundleShortVersionString: \"{v}\"\n        CFBundleVersion: \"{b}\"\n"
                "    settings:\n      base:\n        MARKETING_VERSION: {v}\n        CURRENT_PROJECT_VERSION: {b}\n")

    def test_xcodegen_release_passes(self) -> None:
        r = Repo({"CHANGELOG.md": CHANGELOG_BEFORE, "project.yml": self.XCODEGEN.format(p="iOS", v="2.7.0", b="41")})
        r.commit({"CHANGELOG.md": CHANGELOG_RELEASED, "project.yml": self.XCODEGEN.format(p="iOS", v="2.8.0", b="42")})
        res = r.hygiene()
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertIn("release pull request", res.stdout)

    def test_xcodegen_with_other_change_is_no_release(self) -> None:
        r = Repo({"CHANGELOG.md": CHANGELOG_BEFORE, "project.yml": self.XCODEGEN.format(p="iOS", v="2.7.0", b="41")})
        r.commit({"CHANGELOG.md": CHANGELOG_RELEASED,
                  "project.yml": self.XCODEGEN.format(p="macOS", v="2.8.0", b="42")})
        self.assertIn("code changed without a test change", r.hygiene().stdout)

    def test_release_with_code_change_fails(self) -> None:
        r = self.python()
        r.commit({"CHANGELOG.md": CHANGELOG_RELEASED, "pyproject.toml": PYPROJECT.format(v="1.3.0", deps=""),
                  "src/app.py": "x = 2\n"})
        res = r.hygiene()
        self.assertEqual(res.returncode, 1)
        self.assertIn("code changed without a test change", res.stdout)

    def test_bump_with_other_manifest_change_is_no_release(self) -> None:
        r = self.python()
        r.commit({"CHANGELOG.md": CHANGELOG_RELEASED, "pyproject.toml": PYPROJECT.format(v="1.3.0", deps='"x"')})
        self.assertEqual(r.hygiene().returncode, 1)
        r = self.node()
        r.commit({"CHANGELOG.md": CHANGELOG_RELEASED, "package.json": PACKAGE.format(v="1.3.0"),
                  "package-lock.json": PACKAGE_LOCK.format(v="1.3.0", dep="2.0")})
        self.assertEqual(r.hygiene().returncode, 1)
        r = self.python()
        r.commit({"CHANGELOG.md": CHANGELOG_RELEASED, "pyproject.toml": PYPROJECT.format(v="1.3.0", deps=""),
                  "uv.lock": UV_LOCK.format(v="1.3.0", dep="2.0")})
        self.assertEqual(r.hygiene().returncode, 1)

    def test_changelog_with_new_entry_text_is_no_release(self) -> None:
        r = self.python()
        added = CHANGELOG_RELEASED.replace("- A fix.\n", "- A fix.\n- Sneaked in.\n")
        r.commit({"CHANGELOG.md": added, "pyproject.toml": PYPROJECT.format(v="1.3.0", deps="")})
        self.assertIn("code changed without a test change", r.hygiene().stdout)
        r = self.python()
        removed = CHANGELOG_RELEASED.replace("- Older.\n", "")
        r.commit({"CHANGELOG.md": removed, "pyproject.toml": PYPROJECT.format(v="1.3.0", deps="")})
        self.assertEqual(r.hygiene().returncode, 1)
        r = self.python()
        two = CHANGELOG_RELEASED.replace("## [1.3.0]", "## [1.4.0] - 2026-11-25\n\n## [1.3.0]")
        r.commit({"CHANGELOG.md": two, "pyproject.toml": PYPROJECT.format(v="1.3.0", deps="")})
        self.assertEqual(r.hygiene().returncode, 1)

    def test_version_heading_must_take_over_unreleased(self) -> None:
        r = self.python()
        # the new heading sits below the [Unreleased] content instead of taking it over
        wrong = CHANGELOG_BEFORE.replace("## [1.2.0]", "## [1.3.0] - 2026-11-25\n\n## [1.2.0]")
        r.commit({"CHANGELOG.md": wrong, "pyproject.toml": PYPROJECT.format(v="1.3.0", deps="")})
        self.assertEqual(r.hygiene().returncode, 1)

    def test_manifest_without_version_change_is_no_release(self) -> None:
        r = self.node()
        r.commit({"CHANGELOG.md": CHANGELOG_RELEASED, "package.json": PACKAGE.format(v="1.2.0").replace("  ", "    ")})
        self.assertEqual(r.hygiene().returncode, 1)

    def test_bump_without_changelog_section_is_no_release(self) -> None:
        r = self.python()
        r.commit({"pyproject.toml": PYPROJECT.format(v="1.3.0", deps="")})
        self.assertEqual(r.hygiene().returncode, 1)


class ScopeRulesTest(unittest.TestCase):
    def test_scope_change_needs_adr(self) -> None:
        r = Repo({"docs/SCOPE.md": "# Scope\n", "docs/adr/README.md": INDEX,
                  "docs/adr/0001-record-architecture-decisions.md": GOOD_ADR})
        r.commit({"docs/SCOPE.md": "# Scope\n\nnew direction\n"})
        self.assertIn("docs/SCOPE.md changed without an ADR", r.hygiene().stdout)
        r.commit({"docs/adr/0002-new-direction.md": GOOD_ADR.replace("0001", "0002"),
                  "docs/adr/README.md": INDEX + "| [0002](0002-new-direction.md) | x | Accepted |\n"})
        self.assertEqual(r.hygiene().returncode, 0, r.hygiene().stdout)

    def test_outside_contributor_needs_issue_reference(self) -> None:
        r = Repo()
        r.commit({"src/app.py": "x = 2\n", "tests/test_app.py": "t\n"})
        for assoc in ("CONTRIBUTOR", "FIRST_TIME_CONTRIBUTOR", "NONE"):
            with self.subTest(assoc):
                res = r.hygiene(association=assoc, body="Adds a thing")
                self.assertEqual(res.returncode, 1)
                self.assertIn("linked issue", res.stdout)
                self.assertEqual(r.hygiene(association=assoc, body="Closes #12").returncode, 0)
        self.assertEqual(r.hygiene(association="OWNER", body="no issue").returncode, 0)
        self.assertEqual(r.hygiene(association="", body="no issue").returncode, 0)   # Forgejo: no association

    def test_outside_docs_change_needs_no_issue(self) -> None:
        r = Repo()
        r.commit({"README.md": "# r\n\ntypo fixed\n"})
        self.assertEqual(r.hygiene(association="FIRST_TIME_CONTRIBUTOR", body="typo").returncode, 0)

    def test_size_limit_and_lockfiles(self) -> None:
        r = Repo({".github/repo-kit.yml": "max_lines: 10\n"})
        r.commit({"src/big.py": "x\n" * 11, "tests/test_big.py": "t\n"})
        res = r.hygiene()
        self.assertEqual(res.returncode, 1)
        self.assertIn("exceed 10", res.stdout)
        self.assertEqual(r.hygiene("large-change").returncode, 0)
        r2 = Repo({".github/repo-kit.yml": "max_lines: 10\n"})
        r2.commit({"package-lock.json": "{}\n" * 50, "src/a.py": "x = 3\n", "tests/test_a.py": "t\n"})
        self.assertEqual(r2.hygiene().returncode, 0, r2.hygiene().stdout)
        r3 = Repo({".github/repo-kit.yml": "max_lines: 10\n"})
        r3.commit({"docs/guide.md": "line\n" * 50})   # docs do not count
        self.assertEqual(r3.hygiene().returncode, 0, r3.hygiene().stdout)


class GracePeriodTest(unittest.TestCase):
    def test_new_rule_warns_before_its_date_and_blocks_after(self) -> None:
        r = Repo({".github/repo-kit.yml": "max_lines: 10\n"})
        r.commit({"src/big.py": "x\n" * 11, "tests/test_big.py": "t\n"})
        before = r.hygiene(today="2026-12-14")
        self.assertEqual(before.returncode, 0)
        self.assertIn("blocks from 2026-12-15", before.stdout)
        self.assertEqual(r.hygiene(today="2026-12-15").returncode, 1)

    def test_rules_without_date_block_immediately(self) -> None:
        r = Repo()
        r.commit({"src/app.py": "x = 2\n"})
        self.assertEqual(r.hygiene(today="2000-01-01").returncode, 1)


class ChangelogOrderTest(unittest.TestCase):
    """[Unreleased] sections in Keep a Changelog 1.1.0 order (Added, Changed, Deprecated, Removed,
    Fixed, Security); found by acceptance test 3, where a contributor put Fixed before Changed."""

    BASE = "# Changelog\n\n## [Unreleased]\n\n## [1.0.0] - 2026-01-01\n\n### Fixed\n\n- old\n\n### Added\n\n- old\n"

    def run_with(self, unreleased: str, today: str = "2027-01-01") -> subprocess.CompletedProcess:
        r = Repo({"CHANGELOG.md": self.BASE})
        r.commit({"CHANGELOG.md": self.BASE.replace("## [Unreleased]\n", "## [Unreleased]\n\n" + unreleased),
                  "src/app.py": "x = 2\n", "tests/test_app.py": "t\n"})
        return r.hygiene(today=today)

    def test_standard_order_passes(self) -> None:
        res = self.run_with("### Added\n\n- a\n\n### Changed\n\n- c\n\n### Fixed\n\n- f\n\n### Upgrade notes\n\n- u\n")
        self.assertEqual(res.returncode, 0, res.stdout)

    def test_fixed_before_changed_blocks_after_grace(self) -> None:
        res = self.run_with("### Fixed\n\n- f\n\n### Changed\n\n- c\n")
        self.assertEqual(res.returncode, 1, res.stdout)
        self.assertIn("use each once, in the order Changed, Fixed", res.stdout)

    def test_removed_comes_before_fixed(self) -> None:
        self.assertEqual(self.run_with("### Fixed\n\n- f\n\n### Removed\n\n- r\n").returncode, 1)

    def test_duplicate_section_blocks(self) -> None:
        self.assertEqual(self.run_with("### Added\n\n- a\n\n### Added\n\n- b\n").returncode, 1)

    def test_only_warns_before_its_date(self) -> None:
        res = self.run_with("### Fixed\n\n- f\n\n### Added\n\n- a\n", today="2026-12-14")
        self.assertEqual(res.returncode, 0)
        self.assertIn("blocks from 2026-12-15", res.stdout)

    def test_released_sections_are_not_checked(self) -> None:
        # BASE's 1.0.0 has Fixed before Added: history stays as it is
        self.assertEqual(self.run_with("### Added\n\n- a\n").returncode, 0)


class GithubSlugTest(unittest.TestCase):
    def test_exact_host_only(self) -> None:
        sys.path.insert(0, str(KIT / "scripts"))
        import kit  # noqa: PLC0415
        self.assertEqual(kit.github_slug("https://github.com/o/r.git"), "o/r")
        self.assertEqual(kit.github_slug("git@github.com:o/r.git"), "o/r")
        self.assertEqual(kit.github_slug("ssh://git@github.com/o/r"), "o/r")
        self.assertIsNone(kit.github_slug("https://github.com.evil.example/o/r.git"))
        self.assertIsNone(kit.github_slug("https://evil.example/github.com/o/r.git"))
        self.assertIsNone(kit.github_slug("ssh://git@forge.example.invalid:2222/o/r.git"))


class CodeqlDetectionTest(unittest.TestCase):
    def test_advanced_codeql_workflow_is_detected(self) -> None:
        import base64  # noqa: PLC0415
        sys.path.insert(0, str(KIT / "scripts"))
        import kit  # noqa: PLC0415
        files = {"repos/o/r/contents/.github/workflows": [{"name": "ci.yml", "path": ".github/workflows/ci.yml"},
                                                          {"name": "sec.yml", "path": ".github/workflows/sec.yml"}],
                 "repos/o/r/contents/.github/workflows/ci.yml": {"content": base64.b64encode(b"run: pytest").decode()},
                 "repos/o/r/contents/.github/workflows/sec.yml":
                     {"content": base64.b64encode(b"uses: github/codeql-action/init@x").decode()}}
        original = kit.gh
        try:
            kit.gh = lambda path, **_: files.get(path)
            self.assertTrue(kit.has_codeql_workflow("o/r"))
            del files["repos/o/r/contents/.github/workflows/sec.yml"]
            files["repos/o/r/contents/.github/workflows"].pop()
            self.assertFalse(kit.has_codeql_workflow("o/r"))
        finally:
            kit.gh = original


class GithubAutoMergeTest(unittest.TestCase):
    """Private repositories on a free plan cannot auto-merge; the update PR would stay open."""

    def merge(self, exit_code: int) -> bool:
        sys.path.insert(0, str(KIT / "scripts"))
        import kit  # noqa: PLC0415
        fake = Path(tempfile.mkdtemp())
        (fake / "gh").write_text(f"#!/bin/sh\nexit {exit_code}\n", encoding="utf-8")
        (fake / "gh").chmod(0o755)
        path = os.environ["PATH"]
        os.environ["PATH"] = f"{fake}:{path}"
        try:
            return kit.github_auto_merge("https://github.com/o/r/pull/1", fake)
        finally:
            os.environ["PATH"] = path

    def test_refused_auto_merge_is_reported(self) -> None:
        self.assertFalse(self.merge(1))

    def test_accepted_auto_merge(self) -> None:
        self.assertTrue(self.merge(0))


class ProtectedPushTest(unittest.TestCase):
    """A workflow push to the protected default branch must not run with the run token."""

    def findings_for(self, step: str) -> list[str]:
        sys.path.insert(0, str(KIT / "scripts"))
        import kit  # noqa: PLC0415
        with tempfile.TemporaryDirectory() as d:
            wf = Path(d) / ".forgejo" / "workflows"
            wf.mkdir(parents=True)
            (wf / "build.yml").write_text(f"jobs:\n  build:\n    steps:\n      - run: |\n          {step}\n",
                                          encoding="utf-8")
            return kit.protected_pushes(Path(d))

    def test_push_with_run_token_header_is_a_finding(self) -> None:
        # trackbox build.yml before #123: the checkout's extraHeader overrode the URL credentials
        found = self.findings_for('git push "https://u:${TOKEN}@forge.example/o/r.git" HEAD:main')
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].startswith("push   .forgejo/workflows/build.yml:5 "))

    def test_push_origin_main_is_a_finding(self) -> None:
        self.assertEqual(len(self.findings_for("git push origin main")), 1)

    def test_push_that_resets_the_header_passes(self) -> None:
        self.assertEqual(self.findings_for(
            'git -c http.extraHeader= push "https://u:${TOKEN}@forge.example/o/r.git" HEAD:main'), [])

    def test_push_to_another_repository_or_branch_passes(self) -> None:
        self.assertEqual(self.findings_for("git push"), [])                 # deploy repo clone
        self.assertEqual(self.findings_for("git push origin HEAD:release"), [])
        self.assertEqual(self.findings_for("git push origin v1.2.3"), [])


class ForgejoConfigTest(unittest.TestCase):
    def fake(self, protections: list, fork: bool = False, pulls: list | None = None,
             statuses: dict | None = None):
        calls = []
        pulls, statuses = pulls or [], statuses or {}
        def call(method, path, data=None):
            calls.append((method, path, data))
            if method == "GET" and path == "/repos/o/r":
                return {"default_branch": "main", "fork": fork, "original_url": ""}
            if method == "GET" and path.startswith("/repos/o/r/labels"):
                return [{"name": "bug", "id": 7}]
            if method == "GET" and path == "/repos/o/r/branch_protections":
                return protections
            if method == "GET" and path.startswith("/repos/o/r/pulls?"):
                return pulls
            if method == "GET" and path.startswith("/repos/o/r/commits/"):
                return {"statuses": statuses.get(path.split("/")[5], [])}
            return None
        return call, calls

    def kit(self):
        sys.path.insert(0, str(KIT / "scripts"))
        import kit  # noqa: PLC0415
        return kit

    def test_labels_and_new_protection(self) -> None:
        kit = self.kit()
        call, calls = self.fake([])
        self.assertEqual(kit.cmd_forgejo("o/r", "api", ["ci / test (pull_request)"], False, call=call), 0)
        self.assertIn(("PATCH", "/repos/o/r/labels/7"), [(m, p) for m, p, _ in calls])
        created = {d["name"] for m, p, d in calls if m == "POST" and p == "/repos/o/r/labels"}
        self.assertIn("accepted", created)
        self.assertIn("dependencies", created)   # the Renovate seed's label (#17)
        self.assertNotIn("bug", created)
        post = next(d for m, p, d in calls if m == "POST" and p == "/repos/o/r/branch_protections")
        self.assertEqual(post["rule_name"], "main")
        self.assertTrue(post["enable_push"])
        self.assertEqual(post["status_check_contexts"], ["ci / test (pull_request)", *kit.FORGEJO_CHECKS])

    def test_existing_protection_keeps_its_checks(self) -> None:
        kit = self.kit()
        call, calls = self.fake([{"rule_name": "main", "status_check_contexts": ["Old / x (pull_request)"]}])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            kit.cmd_forgejo("o/r", "api", [], False, call=call)
        self.assertIn("warning: keeping existing required check 'Old / x (pull_request)'", out.getvalue())
        patch = next(d for m, p, d in calls if m == "PATCH" and p == "/repos/o/r/branch_protections/main")
        self.assertEqual(patch["status_check_contexts"], ["Old / x (pull_request)", *kit.FORGEJO_CHECKS])

    def test_required_checks_include_the_pr_profile_of_merged_pull_requests(self) -> None:
        # #39: auto-merge waits only for required checks, so the repository's own PR-profile jobs
        # must be required. Taken from what ran on every sampled merged pull request.
        kit = self.kit()
        ok = lambda c: {"context": c, "status": "success"}  # noqa: E731
        gate, docs = "CI / Quality gate (pull_request)", "CI / Docs (pull_request)"
        pulls = [
            {"merged": True, "head": {"ref": "release/v1.2.0", "sha": "rel"}},   # release profile: not sampled
            {"merged": False, "head": {"ref": "probe", "sha": "red"}},           # closed unmerged: not sampled
            {"merged": True, "head": {"ref": "a", "sha": "a1"}},
            {"merged": True, "head": {"ref": "b", "sha": "b1"}},
            {"merged": True, "head": {"ref": "c", "sha": "c1"}},
        ]
        push = ok("CI / Deploy (push)")   # not a pull-request context: never required
        statuses = {
            "rel": [ok(gate), ok(docs), ok("CI / End-to-end (pull_request)")],
            "red": [ok(kit.FORGEJO_CHECKS[1])],   # unmerged: gate never ran here
            # merged while red, because the gate was not required: it must become required
            "a1": [{"context": gate, "status": "failure"}, ok(docs), push, ok(kit.FORGEJO_CHECKS[0])],
            "b1": [ok(gate), ok(docs), push],
            "c1": [ok(gate), {"context": docs, "status": "skipped"}, push],   # path-filtered job: not required
        }
        call, calls = self.fake([], pulls=pulls, statuses=statuses)
        with contextlib.redirect_stdout(io.StringIO()):
            kit.cmd_forgejo("o/r", "api", [], False, call=call)
        post = next(d for m, p, d in calls if m == "POST" and p == "/repos/o/r/branch_protections")
        self.assertEqual(post["status_check_contexts"], [*kit.FORGEJO_CHECKS, gate])

    def test_no_merged_pull_requests_add_no_checks(self) -> None:
        kit = self.kit()
        call, calls = self.fake([])
        with contextlib.redirect_stdout(io.StringIO()):
            kit.cmd_forgejo("o/r", "api", [], False, call=call)
        post = next(d for m, p, d in calls if m == "POST" and p == "/repos/o/r/branch_protections")
        self.assertEqual(post["status_check_contexts"], kit.FORGEJO_CHECKS)

    def test_tea_login_is_found_on_macos(self) -> None:
        kit = self.kit()
        with tempfile.TemporaryDirectory() as home:
            cfg = Path(home) / "Library" / "Application Support" / "tea" / "config.yml"
            cfg.parent.mkdir(parents=True)
            cfg.write_text("logins:\n  - name: forge\n    token: abc123\n", encoding="utf-8")
            env = {k: v for k, v in os.environ.items() if k != "FORGEJO_TOKEN"}
            with unittest.mock.patch.dict(os.environ, env, clear=True), \
                 unittest.mock.patch.object(Path, "home", return_value=Path(home)):
                self.assertEqual(kit.forgejo_token(), "abc123")

    def test_forgejo_slug(self) -> None:
        kit = self.kit()
        self.assertEqual(kit.forgejo_slug("ssh://git@forge.example.invalid:2222/o/r.git"), "o/r")
        self.assertEqual(kit.forgejo_slug("https://forge.example.invalid/o/r.git"), "o/r")
        self.assertEqual(kit.forgejo_slug("git@forge.example.invalid:o/r.git"), "o/r")

    def test_dry_run_writes_nothing_and_forks_are_refused(self) -> None:
        kit = self.kit()
        call, calls = self.fake([])
        kit.cmd_forgejo("o/r", "api", [], True, call=call)
        self.assertEqual({m for m, _, _ in calls}, {"GET"})
        call, calls = self.fake([], fork=True)
        self.assertEqual(kit.cmd_forgejo("o/r", "api", [], False, call=call), 2)


class DependenciesLabelTest(unittest.TestCase):
    """The label the dependency seeds set and PR hygiene accepts must exist on the forge (#17)."""

    def setUp(self) -> None:
        sys.path.insert(0, str(KIT / "scripts"))
        import kit  # noqa: PLC0415
        self.kit = kit
        self.saved = (kit.gh, kit.forgejo_client)
        self.addCleanup(self.restore)

    def restore(self) -> None:
        self.kit.gh, self.kit.forgejo_client = self.saved
        os.environ.pop("FORGEJO_API", None)
        os.environ.pop("FORGEJO_TOKEN", None)

    def repo(self, origin: str) -> Repo:
        r = Repo({"renovate.json": "{}\n"})
        git(r.root, "remote", "add", "origin", origin)
        return r

    def test_github_setup_creates_the_label(self) -> None:
        self.kit.gh = lambda path, *a, **_: {"private": True} if path == "repos/o/r" else []
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.kit.cmd_github("o/r", [], True)
        self.assertIn("would create label dependencies", out.getvalue())

    def test_score_reports_missing_label_on_github(self) -> None:
        r = self.repo("https://github.com/o/r.git")
        self.kit.gh = lambda path, **_: [{"name": "bug"}] if path == "repos/o/r/labels?per_page=100" else None
        self.assertEqual(self.kit.score(r.root)["updates"][0], "yellow")
        self.assertIn("dependencies", self.kit.score(r.root)["updates"][1])
        self.kit.gh = lambda path, **_: [{"name": "dependencies"}]
        self.assertEqual(self.kit.score(r.root)["updates"], ("green", ""))
        self.kit.gh = lambda path, **_: None     # not readable (offline, no auth): no verdict
        self.assertEqual(self.kit.score(r.root)["updates"], ("green", ""))

    def test_score_reports_missing_label_on_forgejo(self) -> None:
        import urllib.error  # noqa: PLC0415
        r = self.repo("ssh://git@forge.example.invalid:2222/o/r.git")
        self.assertEqual(self.kit.score(r.root)["updates"], ("green", ""))   # no FORGEJO_API: not asked
        os.environ["FORGEJO_API"] = "https://forge.example.invalid/api/v1"
        os.environ["FORGEJO_TOKEN"] = "t"
        calls = []
        labels: list = []
        def client(api, token):
            def call(method, path, data=None):
                calls.append((method, path))
                if isinstance(labels, Exception):
                    raise labels
                return labels
            return call
        self.kit.forgejo_client = client
        self.assertEqual(self.kit.score(r.root)["updates"][0], "yellow")
        self.assertEqual(calls, [("GET", "/repos/o/r/labels?limit=100")])
        labels = [{"name": "dependencies"}]
        self.assertEqual(self.kit.score(r.root)["updates"], ("green", ""))
        labels = urllib.error.HTTPError("u", 401, "Unauthorized", {}, None)
        with self.assertRaises(SystemExit):
            self.kit.score(r.root)
        calls.clear()
        labels = urllib.error.URLError("offline")
        self.assertEqual(self.kit.score(r.root)["updates"], ("green", ""))
        self.assertEqual(len(calls), 1)   # one request, no retry


class UpdateTest(unittest.TestCase):
    """kit.py update against a local bare repository as origin (no network)."""

    def setUp(self) -> None:
        self.r = Repo()
        git(self.r.root, "checkout", "-q", "main")
        self.bare = Path(tempfile.mkdtemp()) / "origin.git"
        git(self.r.root.parent, "init", "-q", "--bare", "-b", "main", str(self.bare))
        git(self.r.root, "remote", "add", "origin", str(self.bare))
        git(self.r.root, "push", "-q", "-u", "origin", "main")
        git(self.r.root, "remote", "set-head", "origin", "main")

    def update(self) -> dict:
        res = subprocess.run([sys.executable, str(KITPY), "update", "--no-push", str(self.r.root)],
                             capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, res.stderr)
        return json.loads(res.stdout.strip().splitlines()[-1])

    def test_repo_without_kit_is_reported_not_changed(self) -> None:
        out = self.update()
        self.assertIn("no kit yet", out["status"])
        self.assertIn("percent", out)
        self.assertFalse((self.r.root / ".claude/worktrees/kit-update").exists())

    def test_outdated_kit_repo_gets_an_update_commit_and_clean_checkout_stays(self) -> None:
        self.r.write({"AGENTS.md": "# A\n\n<!-- repo-kit:begin v1 -->\nold\n<!-- repo-kit:end -->\n"})
        git(self.r.root, "add", "-A")
        git(self.r.root, "commit", "-qm", "kit v1")
        git(self.r.root, "push", "-q", "origin", "main")
        out = self.update()
        self.assertTrue(out["status"].startswith("update:"), out)
        branch = [b for b in git(self.r.root, "branch").split() if b.startswith("chore/repo-kit-update-")]
        self.assertEqual(len(branch), 1)
        self.assertIn("repo-kit:begin v", git(self.r.root, "show", f"{branch[0]}:AGENTS.md"))
        self.assertEqual(git(self.r.root, "status", "--porcelain"), "")   # the checkout itself is untouched

    def test_second_update_on_one_day_takes_a_free_branch_name(self) -> None:
        # The first update's branch stays on the forge after its merge; reusing the name fails the push.
        import datetime as dt  # noqa: PLC0415
        today = f"chore/repo-kit-update-{dt.date.today():%Y%m%d}"
        self.r.write({"AGENTS.md": "# A\n\n<!-- repo-kit:begin v1 -->\nold\n<!-- repo-kit:end -->\n"})
        git(self.r.root, "add", "-A")
        git(self.r.root, "commit", "-qm", "kit v1")
        git(self.r.root, "push", "-q", "origin", "main")
        git(self.r.root, "push", "-q", "origin", f"main:refs/heads/{today}")
        out = self.update()
        self.assertTrue(out["status"].startswith("update:"), out)
        self.assertIn(f"{today}-2", git(self.r.root, "branch").split())

    def test_failing_commit_hook_is_reported_not_crashing(self) -> None:
        self.r.write({"AGENTS.md": "# A\n\n<!-- repo-kit:begin v1 -->\nold\n<!-- repo-kit:end -->\n"})
        git(self.r.root, "add", "-A")
        git(self.r.root, "commit", "-qm", "kit v1")
        git(self.r.root, "push", "-q", "origin", "main")
        hook = self.r.root / ".git" / "hooks" / "pre-commit"
        hook.write_text("#!/bin/sh\necho 'needs the dev container' >&2\nexit 1\n", encoding="utf-8")
        hook.chmod(0o755)
        out = self.update()
        self.assertTrue(out["status"].startswith("failed: commit"), out)
        self.assertIn("needs the dev container", out["status"])
        self.assertIn("finding(s) for an agent", out["status"])
        self.assertFalse((self.r.root / ".claude/worktrees/kit-update").exists())

    def _kit_v1(self) -> None:
        self.r.write({"AGENTS.md": "# A\n\n<!-- repo-kit:begin v1 -->\nold\n<!-- repo-kit:end -->\n"})
        git(self.r.root, "add", "-A")
        git(self.r.root, "commit", "-qm", "kit v1")
        git(self.r.root, "push", "-q", "origin", "main")

    def test_unregistered_old_worktree_folder_is_reported_not_crashing(self) -> None:
        self._kit_v1()
        old = self.r.root / ".claude/worktrees/kit-update"
        old.mkdir(parents=True)
        (old / "keep.txt").write_text("x", encoding="utf-8")
        out = self.update()
        self.assertTrue(out["status"].startswith("failed: worktree remove"), out)
        self.assertTrue((old / "keep.txt").exists())   # never deleted by hand

    def test_worktree_dir_and_commit_prefix_come_from_the_repository_settings(self) -> None:
        self._kit_v1()
        marker = self.r.root.parent / "prefix-ran"
        wrapper = self.r.root.parent / "prefix.sh"
        wrapper.write_text(f'#!/bin/sh\ntouch {marker}\nexec "$@"\n', encoding="utf-8")
        wrapper.chmod(0o755)
        (self.r.root / ".github").mkdir(exist_ok=True)
        (self.r.root / ".github/repo-kit.yml").write_text(
            f"worktree_dir: .worktrees\ncommit_prefix: {wrapper}\n", encoding="utf-8")
        git(self.r.root, "add", "-A")
        git(self.r.root, "commit", "-qm", "settings")
        git(self.r.root, "push", "-q", "origin", "main")
        out = self.update()
        self.assertTrue(out["status"].startswith("update:"), out)
        self.assertTrue(marker.exists())
        self.assertFalse((self.r.root / ".claude/worktrees").exists())

    def test_scorecard_table_and_drop(self) -> None:
        tmp = Path(tempfile.mkdtemp())
        prev = tmp / "prev.md"
        prev.write_text("| Repo | Gesamt |\n|---|---|\n| a | 80 % |\n| b | 50 % |\n", encoding="utf-8")
        lines = "\n".join([json.dumps({"repo": "a", "percent": 70, "score": {"tests": "green", "lint": "red"}}),
                           json.dumps({"repo": "b", "percent": 60, "score": {"tests": "green", "lint": "green"}}),
                           json.dumps({"repo": "c", "status": "fork, skipped"})])
        res = subprocess.run([sys.executable, str(KITPY), "scorecard", "--out", str(tmp / "out.md"),
                              "--previous", str(prev)], input=lines, capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, res.stderr)
        table = (tmp / "out.md").read_text(encoding="utf-8")
        self.assertIn("| a | 70 % | -10 | 🟢 | 🔴 |", table)
        self.assertIn("| b | 60 % | +10 | 🟢 | 🟢 |", table)
        self.assertIn("fork, skipped", table)
        self.assertEqual(res.stdout.strip(), "drop a: 80 % → 70 %")


class KitTest(unittest.TestCase):
    def run_kit(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(KITPY), *args], capture_output=True, text=True, check=False)

    def test_apply_on_empty_repo_creates_setup_and_is_idempotent(self) -> None:
        r = Repo()
        self.assertEqual(self.run_kit("apply", str(r.root)).returncode, 0)
        for rel in ("AGENTS.md", "CLAUDE.md", "CONTRIBUTING.md", "CHANGELOG.md",
                    ".github/pull_request_template.md", ".github/workflows/pr-hygiene.yml",
                    "docs/adr/README.md", "docs/adr/template.md",
                    "docs/adr/0001-record-architecture-decisions.md"):
            self.assertTrue((r.root / rel).exists(), rel)
        self.assertNotIn("{{DATE}}", (r.root / "docs/adr/0001-record-architecture-decisions.md").read_text())
        self.assertEqual(self.run_kit("apply", str(r.root)).stdout, "")   # nothing left to write
        res = self.run_kit("check", str(r.root))
        self.assertEqual(res.returncode, 1)   # seeded AGENTS.md still has TODOs
        self.assertIn("TODO", res.stdout)

    def test_seeded_adr_passes_hygiene(self) -> None:
        r = Repo()
        self.run_kit("apply", str(r.root))
        git(r.root, "add", "-A")
        git(r.root, "commit", "-qm", "kit")
        self.assertEqual(r.hygiene().returncode, 0, r.hygiene().stdout)

    def test_existing_files_keep_their_own_text(self) -> None:
        r = Repo({"AGENTS.md": "# Repo rules\n\nOwn text.\n", "CONTRIBUTING.md": "# Contributing\n\nOwn.\n",
                  "CLAUDE.md": "Claude only.\n", "docs/adr/0007-x.md": "keep\n"})
        self.run_kit("apply", str(r.root))
        agents = (r.root / "AGENTS.md").read_text()
        self.assertTrue(agents.startswith("# Repo rules\n\n<!-- repo-kit:begin"))
        self.assertIn("Own text.", agents)
        self.assertIn("Own.", (r.root / "CONTRIBUTING.md").read_text())
        self.assertTrue((r.root / "CLAUDE.md").read_text().startswith("@AGENTS.md\n\nClaude only."))
        self.assertFalse((r.root / "docs/adr/0001-record-architecture-decisions.md").exists())
        self.assertEqual((r.root / "docs/adr/0007-x.md").read_text(), "keep\n")

    def test_empty_adr_folder_still_gets_adr_0001(self) -> None:
        r = Repo()
        (r.root / "docs" / "adr").mkdir(parents=True)
        self.run_kit("apply", str(r.root))
        self.assertTrue((r.root / "docs/adr/0001-record-architecture-decisions.md").exists())

    def test_block_is_refreshed_not_duplicated(self) -> None:
        r = Repo({"AGENTS.md": "# A\n\n<!-- repo-kit:begin v0 -->\nold\n<!-- repo-kit:end -->\n\nmine\n"})
        self.run_kit("apply", str(r.root))
        text = (r.root / "AGENTS.md").read_text()
        self.assertEqual(text.count("<!-- repo-kit:begin"), 1)
        self.assertNotIn("\nold\n", text)
        self.assertIn("mine", text)

    def test_forgejo_origin_gets_forgejo_workflow(self) -> None:
        r = Repo()
        git(r.root, "remote", "add", "origin", "ssh://git@forge.example.invalid:2222/o/r.git")
        self.run_kit("apply", str(r.root))
        self.assertTrue((r.root / ".forgejo/workflows/pr-hygiene.yml").exists())
        self.assertIn('"minimumReleaseAge": "7 days"', (r.root / "renovate.json").read_text())
        self.assertFalse((r.root / ".github/dependabot.yml").exists())
        self.assertFalse((r.root / ".github/workflows/pr-hygiene.yml").exists())

    def test_github_origin_gets_reusable_workflow(self) -> None:
        r = Repo()
        git(r.root, "remote", "add", "origin", "https://github.com/o/r.git")
        self.run_kit("apply", str(r.root))
        wf = (r.root / ".github/workflows/pr-hygiene.yml").read_text()
        self.assertIn(f"hygiene-reusable.yml@{PINNED} # stable-v2\n", wf)
        self.assertIn(f"security-reusable.yml@{PINNED} # stable-v2\n",
                      (r.root / ".github/workflows/security.yml").read_text())
        self.assertNotIn("{{KIT_SHA}}", wf)   # the placeholder is resolved; ${{ }} expressions stay
        self.assertFalse((r.root / ".forgejo").exists())

    def test_pin_moves_on_apply_and_any_pin_is_in_sync_for_check(self) -> None:
        r = Repo()
        git(r.root, "remote", "add", "origin", "https://github.com/o/r.git")
        self.run_kit("apply", str(r.root))
        wf = r.root / ".github/workflows/pr-hygiene.yml"
        older = wf.read_text().replace(PINNED, "2" * 40)
        wf.write_text(older)
        self.assertNotIn("drift  .github/workflows/pr-hygiene.yml", self.run_kit("check", str(r.root)).stdout)
        wf.write_text(older.replace(f"@{'2' * 40} # stable-v2", "@stable-v2"))   # unpinned, as before ADR-0011
        self.assertIn("drift  .github/workflows/pr-hygiene.yml", self.run_kit("check", str(r.root)).stdout)
        wf.write_text(older)
        self.assertEqual(self.run_kit("apply", str(r.root)).stdout, "wrote .github/workflows/pr-hygiene.yml\n")
        self.assertIn(f"@{PINNED} # stable-v2\n", wf.read_text())

    def test_malformed_pin_override_is_refused(self) -> None:
        r = Repo()
        git(r.root, "remote", "add", "origin", "https://github.com/o/r.git")
        res = subprocess.run([sys.executable, str(KITPY), "apply", str(r.root)], capture_output=True, text=True,
                             check=False, env={**os.environ, "REPO_KIT_SHA": "stable-v2"})
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("40-character", res.stderr)
        self.assertFalse((r.root / ".github/workflows/pr-hygiene.yml").exists())

    def test_forgejo_workflow_change_is_not_code(self) -> None:
        r = Repo()
        r.commit({".forgejo/workflows/x.yml": "on: push\n"})
        self.assertEqual(r.hygiene().returncode, 0)

    def test_v1_pr_template_is_upgraded_custom_one_is_kept(self) -> None:
        r = Repo({".github/pull_request_template.md": "<!-- Definition of Done: CONTRIBUTING.md. Tick only what you did; old -->\n"})
        self.run_kit("apply", str(r.root))
        self.assertIn("Managed by repo-kit", (r.root / ".github/pull_request_template.md").read_text())
        r2 = Repo({".github/pull_request_template.md": "Our own template\n"})
        self.run_kit("apply", str(r2.root))
        self.assertEqual((r2.root / ".github/pull_request_template.md").read_text(), "Our own template\n")
        self.assertIn("custom .github/pull_request_template.md", self.run_kit("check", str(r2.root)).stdout)

    def test_apply_refuses_forks_unless_own_product(self) -> None:
        r = Repo()
        git(r.root, "remote", "add", "upstream", "https://forge.example.invalid/other/project.git")
        res = self.run_kit("apply", str(r.root))
        self.assertEqual(res.returncode, 2)
        self.assertIn("fork", res.stdout)
        self.assertFalse((r.root / "AGENTS.md").exists())
        self.assertEqual(self.run_kit("apply", "--own-product", str(r.root)).returncode, 0)
        self.assertTrue((r.root / "AGENTS.md").exists())

    def test_score_lights(self) -> None:
        r = Repo()
        res = json.loads(self.run_kit("score", "--json", str(r.root)).stdout)
        self.assertEqual(res["disciplines"]["instructions"]["light"], "red")
        self.assertEqual(res["percent"], 0)
        self.run_kit("apply", str(r.root))
        r.write({".github/repo-kit.yml": "ci_exceptions:\n  - \"types: no type checker for this language\"\n",
                 ".github/workflows/ci.yml": "steps:\n  - run: pytest && ruff check . && mutmut run\n"})
        res = json.loads(self.run_kit("score", "--json", str(r.root)).stdout)
        d = {k: v["light"] for k, v in res["disciplines"].items()}
        self.assertEqual(d["instructions"], "yellow")   # seeded AGENTS.md still has TODOs
        self.assertEqual(d["scope"], "yellow")
        self.assertEqual((d["adrs"], d["hygiene"], d["security"]), ("green", "green", "green"))
        self.assertEqual((d["tests"], d["lint"], d["mutation"]), ("green", "green", "green"))
        self.assertEqual(d["types"], "n/a")
        self.assertEqual(d["stop hook"], "yellow")      # FAST_CHECK still TODO
        self.assertTrue(0 < res["percent"] < 100)

    def test_check_reports_drift(self) -> None:
        r = Repo()
        res = self.run_kit("check", str(r.root))
        self.assertEqual(res.returncode, 1)
        self.assertIn("drift  AGENTS.md", res.stdout)


    def test_check_fails_for_hook_and_push_findings(self) -> None:
        # Every finding except "custom" blocks: check exits 1 (cmd_check, AGENTS block "fast check").
        r = Repo()
        self.run_kit("apply", str(r.root))
        for rel in ("AGENTS.md", "docs/SCOPE.md", "scripts/agent-stop-check.sh"):
            f = r.root / rel
            f.write_text(f.read_text(encoding="utf-8").replace("TODO", "filled"), encoding="utf-8")
        self.assertEqual(self.run_kit("check", str(r.root)).returncode, 0)   # baseline: in sync
        r.write({".forgejo/workflows/release.yml": "steps:\n  - run: git push origin HEAD:main\n"})
        res = self.run_kit("check", str(r.root))
        self.assertEqual(res.returncode, 1)
        self.assertIn("push   .forgejo/workflows/release.yml:2", res.stdout)
        (r.root / ".forgejo/workflows/release.yml").unlink()
        r.write({".claude/settings.json": "{}\n"})
        res = self.run_kit("check", str(r.root))
        self.assertEqual(res.returncode, 1)
        self.assertIn("hook   .claude/settings.json", res.stdout)


class KitManagedActionsTest(unittest.TestCase):
    """Actions in kit-managed workflows move in repo-kit, not through Renovate in each repository."""

    def test_renovate_seed_skips_every_kit_managed_forgejo_workflow(self) -> None:
        managed = sorted(str(p.relative_to(KIT / "templates/managed-forgejo"))
                         for p in (KIT / "templates/managed-forgejo/.forgejo/workflows").glob("*.yml"))
        rules = json.loads((KIT / "templates/seed-forgejo/renovate.json").read_text(encoding="utf-8"))["packageRules"]
        skipped = sorted(f for r in rules if r.get("enabled") is False for f in r["matchFileNames"])
        self.assertEqual(skipped, managed)

    def test_forgejo_templates_use_the_checkout_major_of_the_reusable_workflows(self) -> None:
        # The reusable workflows (GitHub) pin actions/checkout v7.0.1; the Forgejo templates follow it.
        for p in (KIT / "templates/managed-forgejo/.forgejo/workflows").glob("*.yml"):
            uses = [ln.split("uses:", 1)[1].strip() for ln in p.read_text(encoding="utf-8").splitlines()
                    if "uses: actions/checkout@" in ln]
            self.assertTrue(uses, p.name)
            self.assertEqual(set(uses), {"actions/checkout@v7"}, p.name)


class ThreeGatesTest(unittest.TestCase):
    """ADR-0012: the loop gate scans secrets, the release profile runs on release/* and nightly."""


    def test_stop_hook_leaves_out_only_the_fast_check_when_told_to(self):
        """AGENT_STOP_FAST_CHECK=off is for systems that run the checks themselves (ADR-0014)."""
        seed = (KIT / "templates/seed/scripts/agent-stop-check.sh").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            hook = Path(tmp, "hook.sh")
            hook.write_text(seed.replace('FAST_CHECK="TODO"', 'FAST_CHECK="touch ran; false"'), encoding="utf-8")
            repo = Path(tmp, "repo")
            repo.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            Path(repo, "a.txt").write_text("a\n", encoding="utf-8")
            subprocess.run(["git", "add", "a.txt"], cwd=repo, check=True)

            def stop(**env):
                Path(repo, "ran").unlink(missing_ok=True)
                done = subprocess.run(["bash", str(hook)], cwd=repo, env={**os.environ, **env},
                                      capture_output=True, text=True, check=False)
                return done.returncode, Path(repo, "ran").exists()

            self.assertEqual(stop(), (2, True))
            self.assertEqual(stop(AGENT_STOP_FAST_CHECK="on"), (2, True))
            self.assertEqual(stop(AGENT_STOP_FAST_CHECK="off"), (0, False))
            Path(repo, "a.txt").write_text("a \n", encoding="utf-8")
            self.assertEqual(stop(AGENT_STOP_FAST_CHECK="off"), (2, False))

    def stop_hook(self, files: dict[str, str]) -> subprocess.CompletedProcess:
        r = Repo()
        self.addCleanup(r.tmp.cleanup)
        hook = (KIT / "templates/seed/scripts/agent-stop-check.sh").read_text(encoding="utf-8")
        r.write({"hook.sh": hook.replace('FAST_CHECK="TODO"', 'FAST_CHECK="true"'), **files})
        # Stand-in for gitleaks: like the real one, it exits 1 when stdin carries a finding. A neutral
        # marker keeps real secret patterns out of this file (the CI secret scan would flag them).
        bin_dir = r.root.parent / f"{r.root.name}-bin"
        bin_dir.mkdir()
        fake = bin_dir / "gitleaks"
        fake.write_text("#!/bin/sh\nif grep -q 'FAKE-SECRET-MARKER'; then echo leak; exit 1; fi\n",
                        encoding="utf-8")
        fake.chmod(0o755)
        env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
        return subprocess.run(["bash", "hook.sh"], cwd=r.root, env=env, capture_output=True, text=True,
                              check=False)

    def test_stop_hook_blocks_a_secret_in_a_new_file(self) -> None:
        res = self.stop_hook({"key.pem": "FAKE-SECRET-MARKER\n"})
        self.assertEqual(res.returncode, 2)
        self.assertIn("Secret scan found a secret", res.stderr)

    def test_stop_hook_blocks_a_secret_in_a_tracked_file(self) -> None:
        res = self.stop_hook({"src/app.py": "# FAKE-SECRET-MARKER\n"})
        self.assertEqual(res.returncode, 2)
        self.assertIn("Secret scan found a secret", res.stderr)

    def test_stop_hook_passes_clean_changes(self) -> None:
        self.assertEqual(self.stop_hook({"src/app.py": "x = 2\n"}).returncode, 0)

    @staticmethod
    def job(rel: str, name: str) -> str:
        """Header of one job (up to its steps) in a workflow file."""
        text = (KIT / rel).read_text(encoding="utf-8")
        return text.split(f"\n  {name}:\n", 1)[1].split("\n    steps:", 1)[0]

    def job_if(self, rel: str, name: str) -> str:
        cond = self.job(rel, name).split("if:", 1)[1].split("\n    runs-on:", 1)[0]
        return " ".join(cond.replace(">-", "").split())

    def test_release_profile_jobs_run_only_on_release_pull_requests_and_nightly(self) -> None:
        self.assertEqual(self.job_if(".github/workflows/security-reusable.yml", "dependency-review"),
                         "github.event_name == 'pull_request' && startsWith(github.head_ref, 'release/')"
                         " && github.event.repository.private == false")
        self.assertEqual(self.job_if("templates/managed-forgejo/.forgejo/workflows/security.yml", "dependency-scan"),
                         "github.event_name == 'schedule' || github.event_name == 'workflow_dispatch'"
                         " || startsWith(github.head_ref, 'release/')")

    def test_pr_profile_secret_scan_runs_on_every_pull_request(self) -> None:
        for rel in (".github/workflows/security-reusable.yml",
                    "templates/managed-forgejo/.forgejo/workflows/security.yml"):
            self.assertNotIn("if:", self.job(rel, "secret-scan"), rel)

    def test_trivy_blocks_release_pull_requests_and_reports_at_night(self) -> None:
        text = (KIT / "templates/managed-forgejo/.forgejo/workflows/security.yml").read_text(encoding="utf-8")
        self.assertIn('code=0; [ "$EVENT" = "pull_request" ] && code=1', text)
        self.assertIn('--exit-code "$code"', text)

    def test_schedule_is_nightly(self) -> None:
        for rel in ("templates/managed/.github/workflows/security.yml",
                    "templates/managed-forgejo/.forgejo/workflows/security.yml"):
            self.assertIn('cron: "23 4 * * *"', (KIT / rel).read_text(encoding="utf-8"), rel)


class HygieneEventRaceTest(unittest.TestCase):
    """#37: Dependabot opens a pull request, then adds labels; each event starts PR hygiene.

    The `opened` run must not judge without the `dependencies` label, and only the latest event's
    run may count for the commit."""

    def test_reusable_reads_labels_at_run_time_not_from_the_event(self) -> None:
        text = (KIT / ".github/workflows/hygiene-reusable.yml").read_text(encoding="utf-8")
        self.assertNotIn("github.event.pull_request.labels", text)
        self.assertIn("\n          LABELS=$(gh api \"repos/$REPO/pulls/$NUMBER\" --jq '[.labels[].name] | join(\",\")')\n",
                      text)
        self.assertIn("          GH_TOKEN: ${{ github.token }}\n", text)   # gh needs it to read the pull request
        self.assertIn('--labels "$LABELS"', text)

    def test_caller_cancels_the_runs_of_earlier_events(self) -> None:
        text = (KIT / "templates/managed/.github/workflows/pr-hygiene.yml").read_text(encoding="utf-8")
        self.assertIn("concurrency:\n  group: pr-hygiene-${{ github.event.pull_request.number }}\n"
                      "  cancel-in-progress: true\n", text)


if __name__ == "__main__":
    unittest.main()
