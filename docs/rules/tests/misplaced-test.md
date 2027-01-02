# tests/misplaced-test

A test file does not live where tests.layout expects it.

- **Category:** tests
- **Activation:** policy — Enabled when tests.layout is mirror.
- **Automatic fix:** none; repair by hand
- **Guide:** Put test files where tests.layout expects them

## Why

A predictable test location lets readers and agents find the tests of a module, and a test whose mirrored source no longer exists is left over from a rename or move. With `layout: mirror` the path decides: tests/billing/test_invoice.py needs app/billing/invoice.py, a package test tests/billing/test_billing.py needs app/billing/. With tests.mirror_suffixes: true, tests/billing/test_billing_refunds.py covers a topic of that package, and tests/billing/test___init__.py covers app/billing/__init__.py. Not every module needs a test. tests.mirror sets the convention, relative to the test root. tests.unmirrored lists the tests that cover no single module; every other rule still checks them.

## Bad

```python
tests/test_invoice.py            # layout: mirror, source app/billing/invoice.py
```

## Good

```python
tests/billing/test_invoice.py
```

## How to fix

Move or rename the file so its path mirrors the module it tests, merge it into that module's test, or name it after the package it tests as a whole. Put integration and end-to-end tests in a directory that tests.unmirrored lists. A missing mirrored source says nothing about whether the tested behaviour exists. Imports through package facades count as imports of the defining module. A move is suggested only when the test imports its subject (or is named exactly after it, marked `evidence: name`); otherwise `expected.candidates` lists the imported modules with their names and mirrored test paths to choose from, and two imported modules of the test's name stay undecided.

## Config

- `tests.layout`
- `tests.mirror`
- `tests.mirror_suffixes`
- `tests.unmirrored`
- `project.test_roots`

Explain it in the terminal with `smelt explain tests/misplaced-test`.
