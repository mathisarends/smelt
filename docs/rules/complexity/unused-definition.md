# complexity/unused-definition

A function, method, class, constant or type alias has no observed use.

- **Category:** complexity
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Delete functions, methods, classes and constants that nothing uses
- **Smell:** Nothing among the analyzed modules, tests and entry points refers to the definition.
- **No smell:** An outside consumer uses it: list it in project.public_api. A framework or plugin host uses it by name: keep it with `# smelt: ignore[complexity/unused-definition] -- <consumer>` on the definition.
- **Fix:** Delete the definition; for a class, delete it with its methods.

## Why

Dead code costs reading and maintenance time and misleads agents into extending it. The rule reports module-level functions, classes, constants and type aliases, and methods, that no analyzed module, test or project entry point refers to. References inside a definition's own body do not count, and an unused class is one finding for the class and its methods. Explicit exports, public names in a package initializer, decorated functions and classes that a framework may register are not reported. Smelt cannot see external consumers or plugin hosts. Deleting one definition can leave another unused, so check again.

## Bad

```python
def _legacy_format(value):
    return value.upper()

def display(value):
    return value.strip()
```

## Good

```python
def display(value):
    return value.strip()
```

## How to fix

Delete the definition, together with the methods of an unused class. Keep a definition that something outside the analyzed code uses with an explicit export, a project.public_api entry or a reasoned inline exception naming that consumer.

## Config

- `rules`
- `overrides`
- `project.public_api`
- `project.test_roots`
- `architecture.composition_root`

Explain it in the terminal with `smelt explain complexity/unused-definition`.
