# layout/forbidden-docstring

A class or function docstring, or a string used as a comment, where the package's docstrings convention forbids it.

- **Category:** layout
- **Activation:** explicit — Enable with rules: {layout/forbidden-docstring: on}.
- **Automatic fix:** none; repair by hand
- **Guide:** Write no docstrings, except on an interface for what its signature cannot say
- **Smell:** A docstring paraphrases the name and signature it sits on and drifts from the code, and an attribute docstring is a comment Python discards.
- **No smell:** Under except: [interfaces] a Protocol or abstract method keeps a docstring for what its signature cannot say. A docstring that code reads at runtime stays by listing its decorator or base class in rules.layout/forbidden-docstring.readers; rules.layout/forbidden-docstring.attribute_readers decides separately which bases keep attribute docstrings.
- **Fix:** Move what the docstring says into names, types and tests and delete it, or list the decorator or base class that reads it in rules.layout/forbidden-docstring.readers, or the base that reads attribute docstrings in rules.layout/forbidden-docstring.attribute_readers.

## Why

Agents write docstrings that paraphrase the name and the signature. except: [interfaces] keeps them on Protocols with their members, and on abstract classes with their abstract methods, because their callers have no code to read. except: [] reports the interfaces too. Every other class and function docstring and every string used as a comment is reported, also in tests. Module docstrings belong to layout/module-docstring-convention.

## Bad

```python
class RetryPolicy:
    """Policy that decides how often a request is retried."""

    attempts: int = 3
    """How many attempts are made."""
```

## Good

```python
class RetryPolicy:
    max_attempts: int = 3
```

## How to fix

Say in code what the docstring says and delete it. List a decorator or base class that reads docstrings at runtime in the matching reader option.

## Config

- `rules.layout/forbidden-docstring.except`
- `rules.layout/forbidden-docstring.readers`
- `rules.layout/forbidden-docstring.attribute_readers`
- `overrides`

Explain it in the terminal with `smelt explain layout/forbidden-docstring`.
