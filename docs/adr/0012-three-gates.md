# ADR-0012: Three gates: loop, integrate, release

- **Status:** Accepted
- **Date:** 2026-12-02

## Context

Agent work in the kit's repositories spent most of its time waiting (#33). Every pull request ran
the whole CI standard of ADR-0006, also the checks that only matter for what ships (dependency
review, static analysis). Agents watched CI after each push, and the self-hosted Forgejo runners
are few, so pull requests queued. ADR-0008 stopped every release for the maintainer's acceptance,
and in practice every merge waited for it too, so pull requests piled up and needed branch updates.

The maintainer decided on 2026-12-02: merge on green CI without acceptance; agents do not wait for
CI; a fast profile for pull requests and a full one for releases and the nightly run; releases of
private repositories by the agent after the release gate, public releases on GitHub only after the
maintainer's approval; repositories that deploy from `main` deploy only from a release tag.

## Decision

Quality is checked at three gates. Each gate checks what is cheap enough to check that often.

| Gate | When | What it checks | Who waits |
|---|---|---|---|
| **Loop** | every commit | the agent stop hook runs the fast check: lint and format, type check, the tests the change affects, a secret scan of the uncommitted changes; target under two minutes | the agent, briefly |
| **Integrate** | every pull request | the **PR profile** of the CI standard: tests, lint and format, type check, build, secret scan, PR hygiene; the pull request merges automatically when it is green | nobody |
| **Release** | the release pull request (head branch `release/…`) and nightly | the **release profile**: the PR profile plus mutation testing, end-to-end tests, vulnerability scan (Trivy), dependency review against the last release, static analysis; a run on a test instance; a list of the ADRs and decisions since the last release | nobody; for public releases the maintainer's approval |

- **Integrate.** The author sets the forge's auto-merge (squash) when opening the pull request and
  moves on to the next task. GitHub: `gh pr merge --auto --squash`, allowed by `kit.py github`.
  Forgejo: the merge API with `"merge_when_checks_succeed": true` (`kit.py update` already does
  this since v2); `kit.py forgejo` makes the PR-profile checks required, so the merge waits for
  them. Before reporting work as done, the author checks the status of their runs once (no
  polling); a red check is their work. Auto-merge is set by the maintainer and the maintainer's
  agents; pull requests of outside contributors are merged by the maintainer after review.
- **Release.** The release profile is selected by the head branch name `release/vX.Y.Z` on pull
  requests and by the nightly schedule. A release pull request passes the release gate when the
  release profile is green, the change ran on a test instance and its description lists the ADRs
  and decisions since the last release. Private repositories (Forgejo) are then merged, tagged and
  published by the agent. Public repositories on GitHub wait for the maintainer's approval of that
  list; the agent then merges, tags and publishes.
- **Deploy.** A repository that deploys automatically deploys from release tags, not from every
  push to `main`.

This supersedes ADR-0006 in where its checks run (dependency review and static analysis move from
every pull request to the release profile; the schedule becomes nightly) and ADR-0008 in who
accepts a release. Their other decisions stay.

## Consequences

- An agent's pull request costs one push: nobody waits for CI or acceptance. A pull request that
  turns red stays open until its author fixes it.
- Forgejo runners run two light jobs per pull request (PR hygiene, secret scan); Trivy and the
  repository's heavy checks run on release pull requests and at night.
- A vulnerable dependency or a static-analysis finding is found at the next nightly run or release
  pull request, not on the pull request that brought it in. On GitHub, Dependabot alerts and the
  CodeQL default setup keep reporting on pull requests (the default setup cannot be limited to
  releases), but they are not required checks. Trivy blocks a release pull request on fixable high
  or critical findings and only reports at night.
- `main` can carry merged code that the release gate has not seen yet; this is why deployments
  start from tags.
- Repositories move their own heavy jobs (mutation, end-to-end, CodeQL advanced setup) to the
  release profile; `docs/CI_STANDARD.md` shows the trigger. The managed workflows reach the
  repositories with the weekly update (ADR-0009, ADR-0011); the stop hook seed reaches only new
  repositories, existing ones add the secret scan by hand.
- Required check names stay the same, so no ruleset or branch protection has to change.

## Alternatives considered

- Keep the full profile on every pull request and only drop the acceptance: still queues on the
  scarce runners.
- An integration branch in front of `main`: one more branch to keep in sync; tags already mark
  what passed the release gate.
- A merge bot that watches CI: out of scope (`docs/SCOPE.md`), and both forges merge on green
  themselves.
- Maintainer acceptance only for pull requests that change the scope or an ADR: the maintainer
  chose acceptance only at release.
