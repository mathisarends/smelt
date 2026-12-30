# Adopting Smelt in an existing project

A first check often reports dozens of findings that come down to a few decisions. Each
import finding carries an `edge` in JSON (`"billing.application -> voice.domain"`; for
cycles, the cycle), and the text output ends with the edges behind several findings.
Settle each edge once: fix the code, or record an intended dependency as policy, e.g. a
`cross_feature` entry.
JSON also lists `groups`, sorted by size: a `facade` group collects the indirect
findings one module relays (its count is what narrowing that facade's exports would
address), an `edge` group counts `direct` and `transitive` findings of one dependency, a
`cycle` group carries the witness import path, a `cause` group joins a direct import
finding (`cause`) with the indirect findings whose chain runs through that import, and
a `test_move` group the tests/misplaced-test files moving between the same directories. Groups cite findings by their `id`; every finding
stays in `violations`, so a group is one decision, not one more defect.

## Introduce checks incrementally

Use `smelt check --statistics rule` to prioritize repairs. Review undecided rules
with `smelt rules --unconfigured --counts`. Enable a rule once its findings are
understood and fixed. Run a full `smelt check` after changing policy.

For an existing project with outstanding findings, check the change against Git.

```bash
smelt check --changed                  # working tree against HEAD
smelt check --staged                   # index against HEAD
smelt check --changed --base origin/main  # branch against its merge base
```

Both sides use the current policy. Comparisons count repeated findings and
track individual dependency edges. A new edge in an existing cycle still
appears even if the shortest example of the cycle stays the same. Strict
coverage gaps remain visible. A full check reports every outstanding finding.

## Document intentional exceptions

When a declaration in `smelt.yml` already states the fact a rule needs,
you should not need a second exception. Report the rule with the declaration
and a small example if it still asks for one.

Silence a single finding inline, always with a reason:

```python
from gateway.infra.sql import Repo  # smelt: ignore[architecture/forbidden-layer-dependency] -- migration tracked in #123
```

Use one full rule name and a nonempty reason. Codes, families, lists,
`ignore-file` and blanket directives leave the finding visible. For a whole file
or a group of files use a reasoned `ignore` entry with `paths` in the YAML policy.
[Where an exception belongs](configuration.md#where-an-exception-belongs) says when
to use which.

Comments within a logical statement cover that statement,
including its continuation lines, so formatting a long call or signature does
not invalidate the exception. The scope ends before the next statement; a
comment on a function signature does not cover its body.

In a multiline import, a comment on the first line or beside the closing
parenthesis covers the whole statement. A comment beside a name covers the
findings on that line and the findings about the import itself, such as an
import of a private module. Neighboring names keep their own findings.

When the reason does not fit beside the code, put the directive on its own line
directly above the statement:

```python
# smelt: ignore[complexity/excess-positional-parameters] -- Python supplies all five import arguments positionally.
@functools.wraps(original)
def _import(name, globals_=None, locals_=None, fromlist=(), level=0):
    ...
```

There it covers what it would cover at the end of the next line of code. Before a
decorator it also covers the decorated definition's header, but never its body.
Other comment lines may stand between the directive and the statement, so several
directives can stack; a blank line ends it. The unused-suppression finding names
the line of a finding the directive missed.

`ignore-next` is the retired spelling of an `ignore` on its own line. It still
works; `meta/unused-suppression` reports it and `smelt check --fix` rewrites it.

Every rule has a page under [docs/rules](rules/). The config `smelt init` writes
names an editor schema with completion, validation and bad/good hover examples
derived from that same catalog. See [editor setup](configuration.md#editor-completion-hover-and-validation).
