# pydantic/prefer-copy-replace

[Full rule and examples](../../integrations/pydantic/prefer-copy-replace.md)

## How to fix

Call copy.replace with the model and the changed fields as keywords. This needs Pydantic 2.10 or newer. copy.replace calls model_copy, so the new values are still not validated at run time; build a new model when they come from outside. check --fix --unsafe-fixes rewrites the call and adds the import. The rewrite is unsafe because another class with a model_copy method may not support copy.replace. Enable rules: {pydantic/prefer-copy-replace: hint}, or select pydantic/prefer-copy-replace.
