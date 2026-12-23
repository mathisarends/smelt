# pydantic/prefer-settings

[Full rule and examples](../../integrations/pydantic/prefer-settings.md)

## How to fix

Declare the variable as a field of a settings class and pass the settings or the value to the code that needs it. Check env_prefix and aliases, so that the variable keeps its name. A fallback becomes a field default, which pydantic/forbidden-settings-default reports where that policy applies; type a credential as pydantic/prefer-secret-type asks. Check how the old code read empty and boolean values, because a field parses them differently: bool(os.getenv(...)) is true for "false" and "0", a bool field is not. An empty value for a bool or int field fails at startup unless SettingsConfigDict(env_ignore_empty=True) keeps the default. State a changed meaning in the change description instead of changing it silently. For a variable such as NO_COLOR or XDG_CACHE_HOME, and for an entry point that runs before the settings exist, add an ignore entry or an inline exception with that reason.
