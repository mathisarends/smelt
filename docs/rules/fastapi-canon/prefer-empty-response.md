# fastapi-canon/prefer-empty-response

[Full rule and examples](../../integrations/fastapi-canon/prefer-empty-response.md)

## How to fix

Keep the existing empty response or declare response=CanonResponse.empty() on the decorator in place of a lone status_code=204. Annotate the handler with -> None and drop the manual return. Check that the request still returns 204 with zero body bytes. Preserve any custom headers, cookies or background tasks. Smelt offers no automatic fix.
