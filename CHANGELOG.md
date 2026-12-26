# Changelog

All notable changes are documented here.
Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versions: [SemVer](https://semver.org/).

## [Unreleased]

### Added

- `kit.py update` reads two optional settings from `.github/repo-kit.yml`: `worktree_dir` (folder
  of the throwaway worktree, default `.claude/worktrees`) and `commit_prefix` (a command the
  commit runs behind, e.g. into a dev container, for pre-commit hooks that need the dev
  environment). Without them nothing changes.

- Skip the second CI run (ADR-0013): `scripts/tested_tree.py` tells a push to the default branch
  whether its tree was already tested green on a pull request, so the heavy test jobs can be
  skipped. Repositories opt in by adding a `gate` job to their `ci.yml`
  ([CI standard](docs/CI_STANDARD.md), with the `if:` that also runs the tests when the gate job fails); nothing changes until they do. Any doubt runs the tests.
- Three gates (ADR-0012, #33): the stop hook seed also scans the uncommitted changes for secrets
  when gitleaks is installed (loop gate). Existing repositories copy the new block from
  `templates/seed/scripts/agent-stop-check.sh` by hand; the weekly update does not touch seeds.

### Changed

- Agents run only the tests of what they change while they work, and everything once at the end
  (ADR-0014). The `AGENTS.md` block brings the rule with the weekly update.
- The stop hook leaves out the fast check when `AGENT_STOP_FAST_CHECK=off` is set, for systems that
  run the checks themselves afterwards. Existing repositories copy the line from
  `templates/seed/scripts/agent-stop-check.sh` by hand.
- The Forgejo workflows `pr-hygiene.yml` and `security.yml` use `actions/checkout@v7` (was v4);
  the weekly `kit.py update` rolls it out. Renovate pull requests that bump actions in these two
  files are superseded by it and can be closed.
- The Forgejo seed `renovate.json` disables Renovate for the two kit-managed workflows, so its
  pull requests no longer drift from the kit. Existing repositories add the same `packageRules`
  entry to their `renovate.json`; the weekly update does not touch seeds.

- The CI standard has two profiles. Every pull request runs the PR profile (tests, lint and
  format, type check, build, secret scan, PR hygiene) and merges automatically when it is green.
  Release pull requests from a `release/…` branch and a nightly run add mutation testing,
  end-to-end tests, the vulnerability scan, dependency review and static analysis. Move your
  repository's own heavy jobs to the release profile with the condition shown in
  `docs/CI_STANDARD.md`.
- The managed security workflows follow the profiles: dependency review (GitHub) runs on release
  pull requests against the last release tag instead of on every pull request; Trivy (Forgejo)
  runs on release pull requests, where it blocks on fixable high or critical findings, and
  nightly, where it reports; the scheduled run is nightly instead of weekly.
- Releases need no acceptance before merge or tag: the release gate (release profile green, a run
  on a test instance, the list of ADRs and decisions since the last release) decides. Private
  repositories are released by the agent; public ones after the maintainer's approval.
  Automatically deploying repositories deploy from release tags.
- The Definition of Done, the AGENTS block and the pull request templates describe the gates:
  authors set auto-merge and do not wait for CI; outside contributors' pull requests are merged by
  the maintainer after review.

### Fixed

- `kit.py update` reports an old, unregistered worktree folder as `failed: worktree remove …`
  instead of crashing, and leaves the folder alone.
- PR hygiene keeps the `dependencies` exemption when a follow-up commit on a bot pull request only
  reformats code (the file is equal once whitespace is ignored) or only edits tool configuration
  (`ruff.toml`, `tsconfig*.json`, `jsconfig*.json`, ESLint, Prettier, Biome, mypy, flake8, rustfmt
  config) (#44). Any other change, including a new file, still needs a test and a changelog entry.
  Quote or trailing-comma changes are not whitespace and still need the waiver label.
- PR hygiene recognises a release pull request of an iOS app built with XcodeGen (#42): the
  version keys `CFBundleShortVersionString`, `CFBundleVersion`, `MARKETING_VERSION` and
  `CURRENT_PROJECT_VERSION` in `project.yml` count as a version bump; any other change to
  `project.yml` still counts as code. Such releases no longer need the `no-test-change` waiver.
- PR hygiene no longer fails on Dependabot pull requests (#37): it reads the labels when it runs
  instead of from the event, so the run for `opened` sees the `dependencies` label Dependabot adds
  right after, and the managed `pr-hygiene.yml` cancels the run of an earlier event of the same
  pull request. Auto-merge goes through again; the weekly update rolls the caller out.
- PR hygiene recognises a release pull request that bumps the version in a
  `manifest.json` (Home Assistant integrations, browser extensions); before, such a release
  needed the `no-test-change` waiver.
- Forgejo auto-merge could merge a pull request whose tests were still running or red: only
  `PR hygiene` and the secret scan were required (#39). `kit.py forgejo` now also requires the
  repository's own PR-profile checks, taken from the checks that ran on each of its latest merged
  pull requests (a job skipped there, such as a release-profile job, stays optional).
  Run `kit.py forgejo owner/repo --api …` again for every Forgejo repository; GitHub
  rulesets already list each repository's checks.
- `kit.py` finds the tea login on macOS (`~/Library/Application Support/tea/config.yml`).

## [2.0.0] - 2026-11-25

### Added

- PR hygiene checks the order of the Keep a Changelog sections under `[Unreleased]` (Added,
  Changed, Deprecated, Removed, Fixed, Security; each once). It warns until 2026-12-15 and blocks
  from then on. The AGENTS block now states this order; it had listed Fixed before Removed.
- `kit.py update` opens the pull request on Forgejo too (with `FORGEJO_API` set) and sets
  "merge when checks succeed" when there are no findings.
- `kit.py forgejo`: labels and default-branch protection on Forgejo (required checks PR hygiene and
  secret scan on merge, no force push or deletion; direct pushes stay possible for CI that commits).
- `kit.py check` (and so the weekly update) reports a workflow that pushes to the protected
  default branch with the run token. Such a push fails on Forgejo with HTTP 500 once the branch is
  protected; the CI standard shows the push that works.
- Forgejo seed `renovate.json` (7 days minimum release age, label `dependencies`).
- PR hygiene accepts dependency updates labelled `dependencies` (Dependabot, Renovate) that only touch
  manifests and lockfiles without a test or changelog change.
- Kit lifecycle (ADR-0009): `kit.py update` (weekly pull into a dated update branch and pull
  request), `kit.py score` and `kit.py scorecard` (traffic light per discipline, trend), grace
  periods for new PR hygiene rules (the scope, issue-link and size rules warn until 2026-12-15).
- `kit.py apply` refuses forks of other people's projects unless `--own-product` (ADR-0010).
- `ci_exceptions` in `.github/repo-kit.yml`; this repository lints with ruff in CI.
- Scope guards (ADR-0007): `docs/SCOPE.md` seed; PR hygiene requires an ADR for scope changes,
  an issue reference for code from outside contributors, and the `large-change` label above 800
  changed lines of code and tests; labels `accepted`, `out-of-scope`, `large-change`.
- CI standard (ADR-0006, `docs/CI_STANDARD.md`) with a managed `security` workflow (gitleaks,
  dependency review; on Forgejo gitleaks and a Trivy report), Dependabot seed with cooldown, agent
  stop hook seed, and security settings in `kit.py github`.
- Release standard (ADR-0008, `docs/RELEASING.md`).

### Changed

- AGENTS block: without a mutation tool, contributors mutate by hand (break each changed branch
  or condition, run the tests, revert) and list each mutant with its result in the pull request;
  reasoning about mutants without running them no longer counts. Outside contributors add their
  handle and the pull request link to their changelog entry once the pull request exists.
  Found by an acceptance test: a fresh contributor agent followed every rule, but the SOP review
  still found surviving mutants it had only reasoned about.
- AGENTS block: mutation testing covers every line a change touches, including edited callers,
  not only new functions; on Forgejo the changelog references issues as bare `#N` (a link would
  leak the forge's host name). Found by a second acceptance test.
- The shared `AGENTS.md` block wins over repository-specific text unless an ADR records the
  exception; it now covers issue-first work, small fixes, mutation testing, deterministic tests,
  commits and branches, Forgejo issue references, changelog style and watching CI.
- The Definition of Done starts with "fits the scope"; the pull request template is managed by the
  kit (v1 copies are upgraded) and checks scope fit.
- `kit.py` keeps a repository's own version of a managed file and reports it as "custom".

### Fixed

- `kit.py update` reports when GitHub refuses auto-merge (private repositories on a plan
  without it) as a finding for an agent, so the weekly run merges the pull request instead of
  leaving it open.
- `kit.py update` takes a free branch name when an update branch of the same day already exists on
  the forge (a second run failed with a rejected push), and Forgejo update pull requests delete
  their branch after the merge.
- PR hygiene accepts release pull requests without waiver labels (#19). It recognises them by the
  diff: only the version of `pyproject.toml` (`[project]` or `[tool.poetry]`) or `package.json`
  changed, plus the project's own entry in `package-lock.json` or `uv.lock`, and `CHANGELOG.md`
  only gained a version heading that takes over the `[Unreleased]` content (compare links at the
  bottom may change). Anything else in the same pull request, such as a new dependency or changelog
  text, keeps the normal rules. Python release pull requests need Python 3.11 or later for the check.
- PR hygiene treats example files (`*.example`, `*.example.*`) as documentation. Scanner ignore
  files (`.gitleaksignore`, `.trivyignore`) stay subject to the rules: an ignore entry needs the
  maintainer's waiver label (maintainer decision 2026-11-25).
- `kit.py github` and `kit.py forgejo` create the `dependencies` label. Renovate on Forgejo drops a
  label that does not exist, so its pull requests failed PR hygiene as code changes (#17). Run
  `kit.py github` or `kit.py forgejo` once per repository; `kit.py score` shows `updates` yellow while the
  label is missing (on Forgejo only with `FORGEJO_API` and a token set).
- `kit.py update` reports a failing commit or push (for example a pre-commit hook that needs the
  repository's dev environment) as a finding for an agent instead of crashing; hooks are never bypassed.
- `kit.py score` treats an older pinned kit commit as in sync, like `check`.
- Managed caller workflows pin repo-kit's reusable workflows to the commit of `stable-v2`
  (`@<sha> # stable-v2`) instead of the branch, which CodeQL reported as `actions/unpinned-tag`
  in every repository (#12, ADR-0011). `kit.py apply` and the weekly `kit.py update` move the pin;
  `kit.py check` accepts any pinned commit. The GitHub seed `dependabot.yml` ignores these pins,
  and `hygiene-reusable.yml` pins `actions/checkout` to a SHA.
- Forgejo security workflow: a push scans only the pushed commits (it scanned the whole history and
  turned `main` red for old findings); the full history and the Trivy report run weekly.
- `renovate.json` is not code for PR hygiene.
- Secret scan on pull requests of private repositories failed with HTTP 403: the reusable
  workflow now grants the job `pull-requests: read` (#9).
- `kit.py github` no longer enables CodeQL default setup in repositories with their own CodeQL
  workflow; GitHub would then reject the workflow's uploads.

### Upgrade notes

- Kit v2 runs on the branch `stable-v2`. Repositories move with `kit.py apply` (the managed
  workflows then call the commit of `stable-v2`, ADR-0011) and fill the new placeholders `kit.py check` reports
  (`docs/SCOPE.md`, `scripts/agent-stop-check.sh`, the fast/full/mutation rows in `AGENTS.md`).
  Repositories that do not re-apply stay on `stable` (v1) unchanged.

## [1.0.0] - 2026-11-24

### Added

- Forgejo repositories (origin not on github.com) get `.forgejo/workflows/pr-hygiene.yml`, which runs the check from `stable` on the `light` runner.
- `kit.py apply | check | github`, managed `AGENTS.md` and `CONTRIBUTING.md` blocks with the
  Definition of Done, seed templates (pull request, issue forms, ADR folder, changelog).
- `pr_hygiene.py` and the reusable workflow `hygiene-reusable.yml` (`@stable`, ADR-0005).

[Unreleased]: https://github.com/bullitt186/repo-kit/compare/v2.0.0...HEAD
[2.0.0]: https://github.com/bullitt186/repo-kit/compare/v1...v2.0.0
[1.0.0]: https://github.com/bullitt186/repo-kit/releases/tag/v1
