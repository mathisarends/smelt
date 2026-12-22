# pydantic/prefer-secret-type

[Full rule and examples](../../integrations/pydantic/prefer-secret-type.md)

## How to fix

Use SecretStr for textual credentials or SecretBytes for binary credentials. Update deliberate plaintext consumers to unwrap explicitly and verify serialization. Keep nonsecret fields unchanged or suppress a misleading field name with a reason, such as an app_key that the vendor publishes or a client_key that holds a file path. No type annotations or consumers are rewritten automatically. Enable rules: {pydantic/prefer-secret-type: warning}; package overrides can restrict adoption.
