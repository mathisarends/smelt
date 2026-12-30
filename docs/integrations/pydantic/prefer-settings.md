# pydantic/prefer-settings

Code that could use pydantic-settings reads an environment variable directly.

- **Category:** pydantic
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Read environment variables through pydantic-settings classes
- **Smell:** A setting is read and converted where it is used, outside the settings classes.
- **No smell:** The platform or another tool defines the variable, or the code runs before the settings exist.
- **Fix:** Add a field to a settings class and pass the value in.

## Why

A direct read bypasses the settings classes: the value has no type, a missing or malformed value surfaces at the read instead of at startup, and no single place lists what a deployment must provide. The rule reports os.getenv(...), os.environ.get(...) and reading os.environ[...] in a root package that imports pydantic_settings somewhere. Writing a variable, membership tests, passing the environment to a subprocess and tests are not reported. The rule cannot tell an application setting from a variable that the platform or another tool defines.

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

Declare the variable as a field of a settings class and pass the value to the code that needs it. Check env_prefix and aliases, so that the variable keeps its name. A field parses empty and boolean values differently: bool(os.getenv(...)) is true for "false", a bool field is not, and an empty value for a bool or int field fails at startup unless env_ignore_empty=True is set. Keep the read of a variable such as NO_COLOR with a reasoned exception.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain pydantic/prefer-settings`.
