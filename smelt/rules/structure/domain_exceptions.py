from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc


class PreferDomainException(Rule):
    activation = POLICIES["modeling/prefer-domain-exception"]
    name = "modeling/prefer-domain-exception"
    code = name
    category = Category.MODELING
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        before_edit=True,
        summary="Production code raises a builtin exception instead of the project hierarchy.",
        rationale=(
            "A project exception hierarchy lets callers tell a domain failure "
            "apart from a programming error. Code that keeps raising "
            "ValueError or RuntimeError for domain failures, or converts "
            "every error into one, forces callers to catch broad builtins and "
            "guess what went wrong. A package override names the project "
            "base, e.g. {base: app.errors.AppError}, and production "
            "code in the package that raises a builtin exception class, with "
            "or without arguments and with or without from, is reported. "
            "NotImplementedError, StopIteration, StopAsyncIteration, "
            "GeneratorExit, KeyboardInterrupt and SystemExit are always "
            "allowed, and the allow list adds more, e.g. [TypeError]. Bare "
            "re-raises, raising caught or project exceptions, names that "
            "shadow a builtin, raises in protocol dunder methods such as "
            "__getattr__ or __getitem__, and pydantic validators, which must "
            "raise ValueError or AssertionError, are not reported. Tests are "
            "not checked."
        ),
        bad=(
            "try:\n"
            "    return self._read(path)\n"
            "except Exception as error:  # surface unreadable files\n"
            '    raise ValueError(f"Could not read {path.name}") from error'
        ),
        good=(
            "from app.errors import ReadError\n\n"
            "try:\n"
            "    return self._read(path)\n"
            "except Exception as error:  # surface unreadable files\n"
            '    raise ReadError(f"Could not read {path.name}") from error'
        ),
        fix=(
            "Raise a subclass of the configured base that names the failure, "
            "and let callers catch that subclass. When callers rely on a "
            "builtin, for example TypeError for wrong argument types, add it "
            "to allow, or turn the rule off in a nested package that "
            "deliberately raises builtins. No automatic rewrite is performed. "
            "Set modeling/prefer-domain-exception: {base: "
            "app.errors.AppError} under rules, or use the same setting in a "
            "package override."
        ),
        canonical=(
            "Raise the project's exception hierarchy instead of builtin exceptions"
        ),
        config=("rules.modeling/prefer-domain-exception", "overrides"),
    )
