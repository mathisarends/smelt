# idioms/prefer-callable

A single public method repeats the class operation or adds only a generic verb.

- **Category:** idioms
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Consider __call__ when a single public method adds no detail to the class operation. Check callers and external contracts first
- **Smell:** ValidateReport.execute adds a generic verb. ReportPresenter.present repeats the operation.
- **No smell:** ReportService.execute leaves the operation open. ReportFormatter.format_as_markdown specifies the output.

## Why

A caller can say validate_report(report) instead of validate_report.execute(report). Smelt splits names at underscores and capitals, keeping acronyms together. It compares whole words without regard to case. A class starting with activate, create, deactivate, delete, export, format, import, parse, present, send, update or validate followed by an object matches execute, run, handle or a repetition of the full class name. A final formatter, parser, presenter, sender or validator matches format, parse, present, send or validate respectively, alone or followed by all the preceding words in order. Other spellings and extra words do not match. Variable names have no effect.

Only plain top-level classes with one public binding qualify. Constructors and private helpers are fine. Smelt skips decorated classes or methods, explicit bases, class keywords, existing __call__ bindings, while True loops, known project subclasses and exact method signatures from simple single-method protocols.

## Bad

```python
class ReportPresenter:
    def present(self, verdict):
        return render(verdict)

return_value = presenter.present(verdict)
```

## Good

```python
class ReportPresenter:
    def __call__(self, verdict):
        return render(verdict)

return_value = present_report(verdict)
```

## How to fix

Find callers, callbacks and external interfaces that require the named method. Keep the name where a contract depends on it. Otherwise name the instance after the operation, rename the method to __call__ and update callers together. Preserve await on async calls. Smelt offers no automatic rewrite.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain idioms/prefer-callable`.
