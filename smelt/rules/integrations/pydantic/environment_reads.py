from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Integration, Rule, RuleDoc


class PreferSettings(Rule):
    integration = Integration.PYDANTIC
    import_roots = frozenset({"pydantic_settings"})
    name = "pydantic/prefer-settings"
    code = name
    category = Category.PYDANTIC
    requires = frozenset({Index.FILES, Index.SYNTAX})
    doc = RuleDoc(
        summary="Code that could use pydantic-settings reads an environment variable directly.",
        rationale=(
            "A direct read bypasses the settings classes: the value has no type, "
            "a missing or malformed value surfaces at the read instead of at "
            "startup, and no single place lists what a deployment must provide. "
            "The rule reports os.getenv(...), os.environ.get(...) and reading "
            "os.environ[...] in a root package that imports pydantic_settings "
            "somewhere. Writing a variable, membership tests, passing the "
            "environment to a subprocess and tests are not reported. The rule "
            "cannot tell an application setting from a variable that the platform "
            "or another tool defines."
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
            "Declare the variable as a field of a settings class and pass the "
            "value to the code that needs it. Check env_prefix and aliases, so "
            "that the variable keeps its name. A field parses empty and boolean "
            'values differently: bool(os.getenv(...)) is true for "false", a bool '
            "field is not, and an empty value for a bool or int field fails at "
            "startup unless env_ignore_empty=True is set. Keep the read of a "
            "variable such as NO_COLOR with a reasoned exception."
        ),
        canonical="Read environment variables through pydantic-settings classes",
        config=("rules", "overrides"),
        smell="A setting is read and converted where it is used, outside the settings classes.",
        no_smell="The platform or another tool defines the variable, or the code runs before the settings exist.",
        repair="Add a field to a settings class and pass the value in.",
        subject="{variable}",
    )
