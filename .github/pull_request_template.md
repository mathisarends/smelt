## Problem and resulting behavior

<!-- Minimal trigger, old/new result and a valid neighboring example. Link the issue. -->

## Policy and compatibility

<!-- Explain activation and parameters for each changed rule. The optional
     House Style lives in smelt/policy/style.yml. Project import boundaries
     live in .smelt/architecture.yml. Explain overrides in smelt.yml. -->

<!-- Existing rule fix or new rule? Code/name, default/opt-in behavior, config changes,
     false-positive boundaries, Python/layout assumptions. State "unchanged" if appropriate. -->

## Validation

<!-- Focused regression and commands/results. For real-project evaluation, record the
     policy used and whether files changed. Note any checks you could not run. -->

## Catalog integration (when adding or changing a rule)

- [ ] Unique stable code/name; explicit registration and complete RuleDoc
- [ ] Regression and valid counterexample; portable fixtures
- [ ] Configuration/schema and agent context updated where applicable
- [ ] Recorded the style or architecture setting and fixed Smelt's own findings, or explained exclusions
- [ ] Generated files refreshed; catalog tests and architecture check pass

<!-- See CONTRIBUTING.md. Remove this checklist for changes unrelated to rules. -->
