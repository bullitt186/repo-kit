# ADR-0013: Skip the heavy tests on the default branch for an already tested tree

- **Status:** Accepted
- **Date:** 2026-12-05

## Context

Every merge starts the CI workflow again on the default branch. Measured over 14 days in three
repositories, 62 to 81 percent of the merges produced a tree identical to the pull request head
that had just passed, so the second run checked nothing new, cost about 9 hours of runner time and
made later pull requests wait. The findings of the second run all lay on trees that differed from
the tested head (a stale pull request); one run on an identical tree was red (probably flaky).
The forge has no merge queue.

## Decision

A repository may add a `gate` job that runs `scripts/tested_tree.py` on pushes to the default
branch; the heavy test jobs depend on it and are skipped when it answers `tested=true`. The answer
is `true` only if the pushed tree equals the tree of a pull request head (second parent, the commit
itself, or the head of `(#N)` in the subject) whose `<workflow> / … (pull_request)` commit statuses
are green. Pull requests, a different tree and every error answer `false`. Secret scan, dependency
and image scans, mutation runs, PR hygiene and the branch protection stay untouched.

## Consequences

- A flaky failure that would only show on the second run of an identical tree is not seen; the next
  pull request or release run catches it. The maintainer accepted this.
- Release checks may rely on the green run of the same tree (`docs/RELEASING.md`).
- The commit statuses must be readable with the job token; if not, the gate answers `false` and
  nothing is skipped.
- Repositories adopt the gate in their own `ci.yml`; the kit does not manage that file.
