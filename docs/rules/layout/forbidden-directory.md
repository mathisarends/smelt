# layout/forbidden-directory

A directory has a name the project does not allow.

- **Category:** layout
- **Activation:** policy — Enabled when project.forbidden_directories names at least one directory.
- **Automatic fix:** none; repair by hand
- **Guide:** Do not create a directory the project forbids

## Why

Some projects do without certain directories, such as misc or examples. List their names in project.forbidden_directories. A name matches whole directory names at any depth below the project root, with the same capitalization. Files of every type count, also outside the source and test roots. A directory without files is not reported. Nested matches give one finding for the outermost directory. Files such as examples.py are not affected. Paths under project.exclude and tool/cache directories are skipped.

## Bad

```text
# With project.forbidden_directories: [misc]
app/misc/dates.py
```

## Good

```text
# With project.forbidden_directories: [misc]
app/dates.py
```

## How to fix

Move the files to a directory the project allows and update references, or delete them. Use a reasoned ignore.paths entry for a directory that an external tool requires.

## Config

- `project.forbidden_directories`
- `project.exclude`
- `ignore`

Explain it in the terminal with `smelt explain layout/forbidden-directory`.
