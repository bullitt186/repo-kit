# CI standard

What every repository's CI must contain, split into two profiles. The Definition of Done in each
repository's `CONTRIBUTING.md` requires the profile that applies to be green; `AGENTS.md` names the
local commands. Decisions: [ADR-0006](adr/0006-ci-standard.md),
[ADR-0012](adr/0012-three-gates.md) (three gates).

| Gate | Runs | Checks |
|---|---|---|
| Loop | the agent while it works; the stop hook when it is done | the tests of what it changes while it works; the fast check and a secret scan of the uncommitted changes once at the end, under two minutes |
| Integrate | **PR profile**, every pull request; merges automatically when green | categories 1 to 6 below |
| Release | **release profile**, on release pull requests (head branch `release/…`) and nightly | the PR profile plus categories 7 to 11 |

## PR profile: every pull request

Fast and light: self-hosted runners are scarce, and the pull request merges as soon as this is
green. The required checks of the branch protection are these.

| # | Category | What it means | Typical tools |
|---|---|---|---|
| 1 | **Tests** | the automated test suite, on every supported variant (models, Python versions, platforms); end-to-end tests belong to the release profile | pytest, vitest/jest, go test, Catch2, cargo test |
| 2 | **Lint and format** | the language's standard linter and a formatter in check mode; style is never argued in review | ruff (lint + format), eslint + prettier, gofmt/golangci-lint, clang-format/clang-tidy, shellcheck, yamllint, markdownlint |
| 3 | **Type check** | where the language has one, in strict mode | mypy --strict, tsc --noEmit, pyright |
| 4 | **Build** | the artefacts the project ships build (firmware, package, image, site) | language build, esphome compile, docker build |
| 5 | **Secret scan** | no credentials enter the history; the pull request's commits | gitleaks (repo-kit `security` workflow) |
| 6 | **PR hygiene** | tests and changelog travel with code, ADR format, scope reference, links | repo-kit `pr-hygiene` |

Coverage is reported with the tests (category 1). A repository may set a minimum that blocks; it
is only ever raised, never lowered to make a change pass.

### Skip the second run on the default branch

A merge starts the workflow again on the default branch, mostly on the very tree the pull request
already tested. A repository may skip the heavy test jobs for that push
([ADR-0013](adr/0013-skip-tests-for-an-already-tested-tree.md)): a first job `gate` runs
`scripts/tested_tree.py` (fetched from the `stable-v2` branch like `pr_hygiene.py`) and the heavy
jobs get `needs: gate` and `if: ${{ !cancelled() && needs.gate.outputs.tested != 'true' }}` (the `!cancelled()` keeps the fail-safe when the gate job itself fails). The gate answers `true` only
for a push whose tree equals a pull request head with a green `<workflow> / … (pull_request)` status;
on pull requests, on a different tree and on any error it answers `false`, so the tests run. Never
skip the secret scan or anything of the release profile this way, and keep the job names, the
required checks are those of the pull request.

```yaml
  gate:
    runs-on: light
    outputs:
      tested: ${{ steps.gate.outputs.tested }}
    steps:
      - uses: actions/checkout@v7
        with:
          fetch-depth: 2
      - id: gate
        env:
          GITHUB_TOKEN: ${{ github.token }}
        run: |
          curl -fsSL https://raw.githubusercontent.com/bullitt186/repo-kit/stable-v2/scripts/tested_tree.py -o /tmp/tested_tree.py
          python3 /tmp/tested_tree.py
```

## Release profile: release pull requests and nightly

Everything slow or expensive. On a release pull request it blocks the release; at night it reports
and a red run becomes a task. A job joins the release profile with this condition (GitHub Actions
and Forgejo Actions alike), next to a nightly `schedule`:

```yaml
if: github.event_name == 'schedule' || github.event_name == 'workflow_dispatch' || startsWith(github.head_ref, 'release/')
```

| # | Category | What | Typical tools |
|---|---|---|---|
| 7 | **Mutation testing** | full run, score reported; locally the repository's mutation command on the lines a change touches (`AGENTS.md`) | mutmut, Stryker, Mull, gremlins |
| 8 | **End-to-end tests** | the shipped artefact against a real or simulated environment, where the project has one | Playwright, integration suites, hardware-in-the-loop |
| 9 | **Vulnerability scan** | all dependencies and images against current advisories; blocks a release pull request on fixable high or critical findings, reports at night; the nightly secret scan covers the full history | Trivy, osv-scanner, gitleaks (full history) |
| 10 | **Dependency review** | no dependency with a known high or critical vulnerability was added since the last release | GitHub dependency review against the last tag (repo-kit `security` workflow, public repositories); Forgejo: Trivy (category 9) |
| 11 | **Static analysis** | security and quality queries on the code; no open high or critical finding at release | CodeQL (GitHub; the default setup also reports on pull requests, not as a required check), Semgrep or the language's analyser (Forgejo) |

Besides CI, the release gate needs a run on a test instance and the list of ADRs and decisions
since the last release ([release standard](RELEASING.md)).

## Dependency updates

Automated update pull requests, weekly, at least 7 days after a release: Dependabot with
`cooldown` (GitHub), Renovate with `minimumReleaseAge` (Forgejo). They pass the PR profile and
merge on green like any other pull request.

## Workflow hardening

- Dependencies are pinned (lockfile or exact versions, images by digest), never `latest`.
- Third-party actions are pinned to a full commit SHA with the version in a comment;
  Dependabot or Renovate keeps the pins current. First-party `actions/*` may use a major tag.
- repo-kit's reusable workflows are called at the commit of its `stable-vN` branch,
  `@<sha> # stable-vN`; `kit.py update` moves the pin weekly, Dependabot ignores it
  ([ADR-0011](adr/0011-callers-pin-the-stable-commit.md)).
- Actions inside the kit-managed workflows move with repo-kit; Renovate skips those files
  (`packageRules` in the Forgejo seed `renovate.json`).
- `permissions:` is set per workflow, `contents: read` by default; a job asks only for what it needs.
- No `pull_request_target` workflow checks out or runs code from the pull request.
- Workflows of outside contributors from forks need maintainer approval before they run; a
  repository with a self-hosted runner requires it for every outside contributor.
- Secrets are never available to pull requests from forks.
- A workflow that pushes to the repository's own protected default branch (a generated
  changelog, a version bump) does not push with the run token: the checkout stores it as
  `http.extraHeader`, which overrides credentials in the push URL, and the run token's bot may not
  push to a protected branch (Forgejo rejects it with HTTP 500 in pre-receive). Push with a token
  of a user who may push, and reset the header for that command:
  `git -c http.extraHeader= push "https://<user>:<token>@<forge>/<owner>/<repo>.git" HEAD:main`.
  `kit.py check` reports such pushes.

## Local equivalents (AGENTS.md "Commands")

Every repository names these commands in the repository part of `AGENTS.md`:

| Row | Purpose |
|---|---|
| Fast check | lint, format check, type check and the unit tests; runs in about a minute and is run once the work is finished, before its commit, also by the agent stop hook (loop gate). While working, only the tests of what changes run ([ADR-0014](adr/0014-test-what-you-change.md)) |
| Full check | everything the PR profile runs that can run locally (all variants, build); run before opening a pull request when the change can affect it |
| Mutation (changed code) | mutation testing of the lines the change touches |

## Agent stop hook

Repositories worked on with Claude Code register a `Stop` hook in the tracked
`.claude/settings.json` that runs the fast check and, where gitleaks is installed, a secret scan of
the uncommitted changes when the working tree has changes (`scripts/agent-stop-check.sh`). This is
the loop gate; keep it under two minutes. Instructions alone are skipped; hooks are not.

A system that starts agents and runs the repository's checks itself afterwards, where the agent
cannot influence them, may set `AGENT_STOP_FAST_CHECK=off` in the agent's environment. The hook then
leaves out the fast check; the secret scan and the whitespace check stay.

## Exceptions

A repository that cannot meet a category (for example no type checker for the language, no
build artefact) says so in its `AGENTS.md` under "Rules specific to this repository", with the
reason. A missing category without a reason is a finding in review.
