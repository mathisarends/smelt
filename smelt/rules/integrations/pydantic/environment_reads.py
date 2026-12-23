from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Integration, Rule, RuleDoc


class PreferSettings(Rule):
    integration = Integration.PYDANTIC
    import_roots = frozenset({"pydantic_settings"})
    name = "pydantic/prefer-settings"
    code = name
    category = Category.PYDANTIC
    default_severity = Severity.HINT
    requires = frozenset({Index.FILES, Index.SYNTAX})
    doc = RuleDoc(
        summary="Code that could use pydantic-settings reads an environment variable directly.",
        rationale=(
            "A direct read bypasses the settings classes: the value has no type, a "
            "missing or malformed value surfaces at the read instead of at startup, and "
            "no single place lists what a deployment must provide. "
            "The rule reports os.getenv(...), os.environ.get(...) and reading "
            "os.environ[...], also through import aliases. It reports only where the "
            "root package that contains the module, or a package below it, imports "
            "pydantic_settings. "
            "Writing or deleting a variable, membership tests, copying the environment "
            "and passing it to a subprocess are not reads of one setting. Names bound "
            "more than once in a file, star imports, other names for os.environ, mapping "
            "parameters and tests are skipped. The rule cannot tell an application "
            "setting from a variable that the platform or another tool defines."
        ),
        bad=(
            "import os\n\n"
            "from pydantic_settings import BaseSettings\n\n"
            "class ServerSettings(BaseSettings):\n    host: str\n\n"
            'def port() -> int:\n    return int(os.getenv("PORT", "8000"))'
        ),
        good=(
            "from pydantic_settings import BaseSettings\n\n"
            "class ServerSettings(BaseSettings):\n    host: str\n    port: int\n\n"
            "def port(settings: ServerSettings) -> int:\n    return settings.port"
        ),
        fix=(
            "Declare the variable as a field of a settings class and pass the settings or "
            "the value to the code that needs it. Check env_prefix and aliases, so that the "
            "variable keeps its name. A fallback becomes a field default, which "
            "pydantic/forbidden-settings-default reports where that policy applies; type a "
            "credential as pydantic/prefer-secret-type asks. "
            "Check how the old code read empty and boolean values, because a field parses "
            'them differently: bool(os.getenv(...)) is true for "false" and "0", a bool '
            "field is not. An empty value for a bool or int field fails at startup unless "
            "SettingsConfigDict(env_ignore_empty=True) keeps the default. State a changed "
            "meaning in the change description instead of changing it silently. "
            "For a variable such as "
            "NO_COLOR or XDG_CACHE_HOME, and for an entry point that runs before the "
            "settings exist, add an ignore entry or an inline exception with that reason."
        ),
        canonical="Read environment variables through pydantic-settings classes",
        config=("rules", "overrides"),
        smell="A setting is read and converted where it is used, outside the settings classes.",
        no_smell="The platform or another tool defines the variable, or the code runs before the settings exist.",
        repair="Add a field to a settings class and pass the value in.",
        subject="{variable}",
    )
