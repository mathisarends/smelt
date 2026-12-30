# pydantic/prefer-settings

[Full rule and examples](../../integrations/pydantic/prefer-settings.md)

## How to fix

Declare the variable as a field of a settings class and pass the value to the code that needs it. Check env_prefix and aliases, so that the variable keeps its name. A field parses empty and boolean values differently: bool(os.getenv(...)) is true for "false", a bool field is not, and an empty value for a bool or int field fails at startup unless env_ignore_empty=True is set. Keep the read of a variable such as NO_COLOR with a reasoned exception.
