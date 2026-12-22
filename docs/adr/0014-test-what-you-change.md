# ADR-0014: Agents test what they change, and everything once

- **Status:** Accepted
- **Date:** 2026-12-23
- **Relations:** amends [0012](0012-three-gates.md) (loop gate)

## Context

ADR-0012 said the loop gate runs "the tests the change affects", but the CI standard and the
`AGENTS.md` block asked for the whole fast check before every commit and for a test run after each
hand-made mutant, without saying which tests. The stop hook ran the fast check again whenever an
agent stopped with changes, also an agent that only reviewed them. Measured on seven jobs of
coding agents (170 minutes), about a third of the time went into the agents' own test runs, in one
job ten minutes into one series of mutants.

## Decision

- While an agent works, it runs only the tests of what it changes, also for mutants. When it
  believes it is done, it runs the fast check once, and the full check where the change can affect it.
- The stop hook stays the safety net at the end. `AGENT_STOP_FAST_CHECK=off` leaves out its fast
  check, for systems that start agents and run the checks themselves where the agent cannot
  influence them. The secret scan and the whitespace check always run.
- What has to be green before a merge does not change: the pull request profile runs every test.

## Consequences

An agent can notice later that it broke something elsewhere: at its own final run instead of at the
next small step. Existing repositories copy the new line of the stop hook by hand; the weekly
update does not touch seeds. Whoever sets the variable without running the checks loses the loop gate.

## Alternatives considered

- Choosing the affected tests by a tool (pytest-testmon, `vitest --changed`): one more dependency for
  each language, and what it misses stays unseen. A repository may still do it for itself.
- A build system that caches results (Bazel): test suites here take seconds to minutes; describing
  every dependency would cost more than it saves.
