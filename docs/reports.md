# Reports

Choose the output of `smelt check` for a terminal, a script or CI.

## One line per finding

```bash
smelt check --format concise
```

```text
src/app/domain/order.py:4:1 complexity/excess-positional-parameters [suggestion] total accepts 4 positional parameters; style allows 3 -> Make d keyword-only by placing * after c; pass them by keyword at call sites.
```

The repair follows the arrow. `[fix]`, `[unsafe fix]` and `[suggestion]` mark
findings that carry an edit.

## Evidence for each finding

```bash
smelt check --format text
```

```text
src/app/domain/order.py:1:28  architecture/forbidden-layer-dependency
  domain must not depend on api
    from app.api.routes import ROUTES
                               ^^^^^^
  Allowed: domain → (nothing)
  Repair: domain depends on no other layer. Define what it needs as an abstraction in
          domain and implement it in an outer layer.
```

`--verbose` prints the same evidence and also lists indirect import findings.

## Counts

```bash
smelt check --statistics rule
smelt check --statistics member
```

```text
4  architecture/forbidden-layer-dependency
1  complexity/excess-positional-parameters
```

`member` counts per uv workspace member.

## JSON

```bash
smelt check --changed --format json
```

```json
{
  "schema_version": 4,
  "status": "failed",
  "summary": {"findings": 1, "modules": 8, "suppressed": 0, "ignored": 0, "in_debt": 0},
  "scope": {"mode": "changed"},
  "violations": [
    {
      "id": "ebcb0ca180f3",
      "rule": "complexity/excess-positional-parameters",
      "path": "src/app/domain/order.py",
      "line": 4,
      "hint": "Make d keyword-only by placing * after c; pass them by keyword at call sites.",
      "fix": {
        "applicability": "display",
        "edits": [
          {"line": 4, "column": 20, "end_line": 4, "end_column": 20, "original": "", "replacement": "*, "}
        ]
      }
    }
  ],
  "configuration_diagnostics": [],
  "groups": []
}
```

This excerpt leaves out some fields. `summary.findings` counts `violations` and
`configuration_diagnostics` together.

## Errors as JSON

```bash
smelt check --format json --statistics bogus
```

```json
{
  "schema_version": 4,
  "status": "error",
  "error": {
    "kind": "usage",
    "message": "argument --statistics: invalid choice: 'bogus' (choose from rule, member)",
    "input": {"option": "--statistics", "value": "bogus"},
    "config": null
  }
}
```

`kind` is `usage`, `config` or `analysis`.

## CI annotations

```bash
smelt check --format github
smelt check --format sarif > smelt.sarif
```

Paths are relative to the repository root, also with a nested `--config`.

## Policy coverage

```bash
smelt check --strict-coverage
smelt check --show-coverage --format json
```

`--strict-coverage` fails when Smelt does not check a source file: its package
is not selected, or its exclusion has no reason. An architecture that declares
`layers` or `features` must also give each of its modules a place there or under
`shared`, `wiring` or `composition_root`. Other settings ask nothing of the
remaining modules, and each uv workspace member decides for itself.

`--show-coverage` lists the status of each file. A module without a role stays
`unclassified` there, also where none is required. With `--changed` or
`--staged`, older gaps fail the check too.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | No findings |
| 1 | Findings, or a `--diff` with fixes |
| 2 | Invalid option, configuration or source |
