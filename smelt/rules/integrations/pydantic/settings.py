from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Integration, Rule, RuleDoc


class SecretSettingsField(Rule):
    integration = Integration.PYDANTIC
    import_roots = frozenset({"pydantic", "pydantic_settings"})
    name = "pydantic/prefer-secret-type"
    code = name
    category = Category.PYDANTIC
    default_severity = Severity.WARNING
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A secret-named settings field accepts an unwrapped str or bytes value.",
        rationale="Pydantic SecretStr and SecretBytes mask ordinary string/repr/JSON representations. This opt-in review recognizes top-level, undecorated BaseSettings classes and same-file subclasses through stable direct import aliases. Secret names are password, passwd, secret, api_key, private_key, secret_key, app_key, client_key, encryption_key, access_token, refresh_token and token, including underscore-delimited suffixes. access_key is left out, because it is the identifier that goes with a secret_key, and so is key alone. It reviews str/bytes inside quoted annotations, unions, Optional and Annotated. Correct Secret types, unknown/custom types, cross-file inheritance, dynamic aliases and shadowed bindings are outside this check. Public keys, token counts and nonsecret settings remain valid. Field names are review evidence, not proof of sensitivity or absence of leaks. Defaults and secret values are never included in diagnostics.",
        bad="from pydantic_settings import BaseSettings\n\nclass Settings(BaseSettings):\n    api_key: str\n    database_password: str | None = None",
        good="from pydantic import SecretStr\nfrom pydantic_settings import BaseSettings\n\nclass Settings(BaseSettings):\n    api_key: SecretStr\n    database_password: SecretStr | None = None",
        fix="Use SecretStr for textual credentials or SecretBytes for binary credentials. Update deliberate plaintext consumers to unwrap explicitly and verify serialization. Keep nonsecret fields unchanged or suppress a misleading field name with a reason, such as an app_key that the vendor publishes or a client_key that holds a file path. No type annotations or consumers are rewritten automatically. Enable rules: {pydantic/prefer-secret-type: warning}; package overrides can restrict adoption.",
        canonical="Type secret settings fields as SecretStr or SecretBytes",
        config=("rules", "overrides"),
    )
