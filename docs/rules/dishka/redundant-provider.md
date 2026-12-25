# dishka/redundant-provider

[Full rule and examples](../../integrations/dishka/redundant-provider.md)

## How to fix

Review registering the constructor directly. Verify its type hints and Dishka dependency/component markers supply the same inputs; Dishka also requests parameters that have a default. Preserve class-level scope and explicit scope/cache/provides/override options. Keep factories with initialization logic or finalization. Suggested registrations use the canonical provide spelling; preserve the actual import alias when editing. No automatic rewrite is performed. Enable rules: {dishka/redundant-provider: hint}.
