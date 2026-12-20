# pydantic/forbidden-settings-default

[Full rule and examples](../../integrations/pydantic/forbidden-settings-default.md)

## How to fix

Remove the default and state the value in each deployment and in the development and test environment files. Keep a nullable field required as well, so that its absence is a decision. Removing a default makes startup fail where the variable is missing, so provide the values first. Suppress a deliberate fallback with a reason. No automatic rewrite is performed; package overrides can restrict adoption.
