# fastapi/missing-route-contract

[Full rule and examples](../../integrations/fastapi/missing-route-contract.md)

## How to fix

Add the missing arguments to the decorator. To keep the API as it is, declare the status the route returns today, the model from the return annotation, and response_model=None where the route returns a Response or no body. A new operation_id renames the method in generated clients, so regenerate them, or declare the generated ID if it has to stay. No source is rewritten. Enable rules: {fastapi/missing-route-contract: error}.
