# layout/excess-module-name-parts

A module filename has more underscore-separated parts than allowed.

- **Category:** layout
- **Activation:** explicit — Enable by rule setting or --select.
- **Severity when active:** hint
- **Automatic fix:** none; repair by hand
- **Guide:** Keep module filenames within the configured part limit

## Why

A long name may repeat context from the package or describe several responsibilities. Smelt counts nonempty parts of the filename stem. Leading, trailing and repeated underscores add no parts. For example, _oauth_popup.py has two parts. Packages, dunder modules and separately discovered tests are outside scope.

## Bad

```text
app/oauth/oauth_state_cookies.py
```

## Good

```text
app/oauth/cookies.py
```

## How to fix

Remove context already supplied by the package. Combine related definitions in one module, or group separate responsibilities in a package. Keep names descriptive and update imports and exports. Set max on the rule or in a package override (default 2, minimum 1).

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain layout/excess-module-name-parts`.
