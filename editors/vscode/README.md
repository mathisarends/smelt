# Smelt Architecture

This local language extension provides syntax highlighting, comment toggling,
bracket matching, indentation and snippets for `.smelt` files. It contains no
executable extension code. Use `smelt check` for policy validation and
`smelt config show --sources` to inspect the effective rules.

## Use it

From a checkout, open an editor window with the extension loaded.

```sh
code --extensionDevelopmentPath="$PWD/editors/vscode" .
```

For a local installation, package the extension in this directory.

```sh
npx @vscode/vsce package --no-dependencies --skip-license --out smelt-architecture.vsix
code --install-extension smelt-architecture.vsix
```

In a new `.smelt` file, type `smelt-features` or `smelt-layers` and select
the snippet. Tab through the names. Use `smelt-row` for another permission
or `smelt-exception` inside an exceptions block. End a line with a comma
to continue a list on the next indented line.

See the [architecture file guide](https://github.com/mathisarends/smelt/blob/main/docs/architecture-files.md)
for the grammar, migration and a complete example.
