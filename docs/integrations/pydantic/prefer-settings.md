# pydantic/prefer-settings

Code that could use pydantic-settings reads an environment variable directly.

- **Category:** pydantic
- **Activation:** explicit — Enable by rule setting or --select.
- **Severity when active:** hint
- **Automatic fix:** none; repair by hand
- **Guide:** Read environment variables through pydantic-settings classes
- **Smell:** A setting is read and converted where it is used, outside the settings classes.
- **No smell:** The platform or another tool defines the variable, or the code runs before the settings exist.
- **Fix:** Add a field to a settings class and pass the value in.

## Why

A direct read bypasses the settings classes: the value has no type, a missing or malformed value surfaces at the read instead of at startup, and no single place lists what a deployment must provide. The rule reports os.getenv(...), os.environ.get(...) and reading os.environ[...], also through import aliases. It reports only where the root package that contains the module, or a package below it, imports pydantic_settings. Writing or deleting a variable, membership tests, copying the environment and passing it to a subprocess are not reads of one setting. Names bound more than once in a file, star imports, other names for os.environ, mapping parameters and tests are skipped. The rule cannot tell an application setting from a variable that the platform or another tool defines.

## Bad

```python
import os

from pydantic_settings import BaseSettings

class ServerSettings(BaseSettings):
    host: str

def port() -> int:
    return int(os.getenv("PORT", "8000"))
```

## Good

```python
from pydantic_settings import BaseSettings

class ServerSettings(BaseSettings):
    host: str
    port: int

def port(settings: ServerSettings) -> int:
    return settings.port
```

## How to fix

Declare the variable as a field of a settings class and pass the settings or the value to the code that needs it. Check env_prefix and aliases, so that the variable keeps its name. A fallback becomes a field default, which pydantic/forbidden-settings-default reports where that policy applies; type a credential as pydantic/prefer-secret-type asks. Check how the old code read empty and boolean values, because a field parses them differently: bool(os.getenv(...)) is true for "false" and "0", a bool field is not. An empty value for a bool or int field fails at startup unless SettingsConfigDict(env_ignore_empty=True) keeps the default. State a changed meaning in the change description instead of changing it silently. For a variable such as NO_COLOR or XDG_CACHE_HOME, and for an entry point that runs before the settings exist, add an ignore entry or an inline exception with that reason.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain pydantic/prefer-settings`.
