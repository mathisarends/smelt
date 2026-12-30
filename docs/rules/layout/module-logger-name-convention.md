# layout/module-logger-name-convention

A module logger is bound to a name other than the configured module_logger_name.

- **Category:** layout
- **Activation:** policy — Enabled when style or a package override sets module_logger_name.
- **Automatic fix:** none; repair by hand
- **Guide:** Bind the module logger to the configured module_logger_name
- **Smell:** A module binds logging.getLogger(__name__) to a name other than the configured one.
- **No smell:** A logger name that code outside the project imports; keep it with a reasoned suppression or set the name in a package override.
- **Fix:** Rename the module logger to the configured name and update its references; resolve a collision with an existing binding first.

## Why

With one name for module loggers, such as logger or _logger, every module logs the same way and the spelling needs no correction in review. The rule reports a module-level assignment of logging.getLogger(__name__) to another name than style.module_logger_name. Loggers with another name argument, custom factories and local or conditional assignments are not checked. Placement belongs to layout/misplaced-module-logger.

## Bad

```python
# style: {module_logger_name: logger}
import logging

_logger = logging.getLogger(__name__)


def refresh() -> None:
    _logger.info("Refreshing the catalog")
```

## Good

```python
import logging

logger = logging.getLogger(__name__)


def refresh() -> None:
    logger.info("Refreshing the catalog")


# a module that already imported another logger as logger
import logging

from app.audit import logger as audit_logger

logger = logging.getLogger(__name__)
```

## How to fix

Rename the binding and update its references, including imports in other modules; the name passed to getLogger stays __name__. When the module already binds the configured name to something else, rename that binding first. Set style.module_logger_name, or the style of a package override, to enable the rule.

## Config

- `style.module_logger_name`
- `overrides`

Explain it in the terminal with `smelt explain layout/module-logger-name-convention`.
