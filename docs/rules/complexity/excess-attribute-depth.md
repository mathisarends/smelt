# complexity/excess-attribute-depth

Review a method call reached through multiple instance attributes.

- **Category:** complexity
- **Activation:** explicit — Enable with rules: {complexity/excess-attribute-depth: on}.
- **Automatic fix:** none; repair by hand
- **Guide:** Call methods on direct collaborators, not through chains of instance attributes
- **Smell:** A method reaches through one stored collaborator into another, so it depends on how they are wired.
- **No smell:** Navigating the namespaces of an SDK client, or reading values from a settings or record object. Declare such types once under rules.complexity/excess-attribute-depth (namespace_types, instance_factories) instead of suppressing each call.
- **Fix:** Inject the collaborator the method needs, or ask the direct collaborator to perform the operation; a local variable alone changes nothing.

## Why

An instance method that reaches through several stored collaborators depends on their internal arrangement. The rule reports calls with at least two consecutive attribute accesses from the instance before the first method call, such as self.browser.input.motor(). Calls on a direct collaborator, pure data reads, calls on a field a project class annotates as a read-only value such as str, Path or SecretStr, and paths through known modules, namespaces, settings or record types are excluded. Smelt takes the types from annotations, constructor assignments and project base classes; declare SDK types it cannot know under rules.complexity/excess-attribute-depth. An intentional namespace can be a valid conclusion.

## Bad

```python
class Controller:
    def aim(self, width, height):
        return self.browser.input.motor().aim(width, height)
```

## Good

```python
class Controller:
    def __init__(self, motor):
        self.motor = motor

    def aim(self, width, height):
        return self.motor.aim(width, height)
```

## How to fix

Receive the needed collaborator directly or ask the direct collaborator to perform the operation. A local variable alone does not reduce the coupling. Keep intentional API navigation with a package override or a reasoned suppression.

## Config

- `rules`
- `rules.complexity/excess-attribute-depth`
- `overrides`

Explain it in the terminal with `smelt explain complexity/excess-attribute-depth`.
