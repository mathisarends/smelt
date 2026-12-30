# Smelt documentation

Smelt is a programmatically enforced style guide for Python: every convention
in `smelt.yml` is a check that runs on each edit, commit and CI run. Start with
the [README](../README.md).

## Learning path

| Level | Guide | You can… |
| --- | --- | --- |
| 1 | [First check](01-first-check.md) | write the first rules and act on findings |
| 2 | [Architecture boundaries](02-architecture-boundaries.md) | enforce layers, features and third-party imports |
| 3 | [Tests that mirror the source](03-test-layout.md) | enforce test layout and test conventions |
| 4 | [The agent loop](04-agent-loop.md) | have agents check their own work before a commit |
| 5 | [Existing codebases](05-existing-codebases.md) | introduce checks incrementally |
| 6 | [Scaling the policy](06-scaling-the-policy.md) | add package APIs, shared configs and workspaces |

## Reference

| Topic | Guide |
| --- | --- |
| Shared Smelt conventions | [Smelt Policy](policy.md) |
| Settings on top of the shared conventions | [Project settings](policy-settings.md) |
| Overlapping checks and repairs | [Using Smelt with Ruff](ruff.md) |
| Every configuration key | [Configuration](configuration.md) |
| Enabling and selecting rules | [Rule activation](rule-selection.md) |
| Every rule | [Rule catalog](rules/README.md) (generated) |
| Layers, features, coverage | [Architecture as code](architecture.md) |
| What a package offers | [Package APIs](structure.md) |
| Code conventions and limits | [Source conventions](source-conventions.md) |
| Test rules | [Test policies](testing.md) |
| Commands | [Commands](cli.md) |
| Report formats and exit codes | [Reports](reports.md) |
| Hooks and CI | [Agents, hooks and CI](integrations.md) |
| Git comparisons | [Incremental adoption](adoption.md) |
| Migration | [Upgrading](upgrading.md), [changelog](../CHANGELOG.md) |

## Project

[Vision](vision.md) · [Contributing](../CONTRIBUTING.md) ·
[Agent workflow](agent-workflow.md) · [Benchmarks](benchmarks/README.md) · [Review backlog](review.md)
