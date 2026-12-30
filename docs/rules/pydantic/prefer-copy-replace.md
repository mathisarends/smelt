# pydantic/prefer-copy-replace

[Full rule and examples](../../integrations/pydantic/prefer-copy-replace.md)

## How to fix

Call copy.replace with the model and the changed fields as keywords. This needs Pydantic 2.10 or newer. The new values are still not validated at run time; build a new model when they come from outside. check --fix --unsafe-fixes rewrites the call and adds the import.
