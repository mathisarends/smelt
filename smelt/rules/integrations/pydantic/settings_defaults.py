from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Integration, Rule, RuleDoc


class SettingsFieldDefault(Rule):
    integration = Integration.PYDANTIC
    import_roots = frozenset({"pydantic", "pydantic_settings"})
    name = "pydantic/forbidden-settings-default"
    code = name
    category = Category.PYDANTIC
    default_severity = Severity.WARNING
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="An environment-backed settings field declares a fallback value.",
        rationale="A default on a settings field turns missing configuration into a silent choice: a deployment that forgets the variable starts with the value of another environment. Projects that want configuration to fail at startup declare every field as required. Enable this opt-in rule when that is the policy; a default is ordinary Pydantic otherwise. It recognizes top-level, undecorated classes that reach BaseSettings from pydantic_settings, pydantic or pydantic.v1, including through project base classes, re-exports and other modules. It reports annotated fields with a value, including a constructed object such as SecretStr(...), and Field calls with a default or default_factory. Field without a default, an ellipsis, model_config, private attributes and ClassVar annotations are not defaults. Calls of lowercase functions, Annotated metadata, unpacked arguments, defaults inherited from a model that is not a settings class, star imports and rebound names are outside this check. Values are never included in diagnostics.",
        bad='from pydantic_settings import BaseSettings\n\nclass Settings(BaseSettings):\n    database_url: str = "sqlite:///local.db"',
        good="from pydantic_settings import BaseSettings\n\nclass Settings(BaseSettings):\n    database_url: str",
        fix="Remove the default and state the value in each deployment and in the development and test environment files. Keep a nullable field required as well, so that its absence is a decision. Removing a default makes startup fail where the variable is missing, so provide the values first. Suppress a deliberate fallback with a reason. No automatic rewrite is performed; package overrides can restrict adoption.",
        canonical="Declare settings fields without defaults",
        config=("rules", "overrides"),
        smell="Missing configuration starts the process with a value nobody chose for it.",
        no_smell="Keep a default that is the same in every environment by design; suppress it with that reason.",
        repair="Remove the default and set the value in each environment.",
        group_by=("class",),
        subject="{class}.{field}",
    )
