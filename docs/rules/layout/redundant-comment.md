# layout/redundant-comment

A comment or docstring only restates the name it documents.

- **Category:** layout
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Avoid comments and docstrings that only repeat a name

## Why

A comment that repeats the name below it adds reading time and no information, and it drifts once the code changes. The rule compares words, not meaning. It reports a comment block directly above a definition or assignment, or a docstring, when every word except articles, prepositions and filler words also occurs in the name. Tool directives, license text, TODO markers and links are left alone, and tests are not checked. Paraphrases with synonyms are not recognized.

## Bad

```python
# Get user by id
def get_user_by_id(user_id: UserId) -> User: ...

class OrderRepository:
    """Repository for orders."""
```

## Good

```python
# Cached because the upstream API is rate limited.
def get_user_by_id(user_id: UserId) -> User: ...

class OrderRepository:
    """Orders by customer; archived orders are never returned."""
```

## How to fix

Say why the code exists or what is non-obvious about it, or remove the comment. When layout/module-docstring-convention requires the docstring, the finding says so: write a better docstring instead of removing it.

## Config

- `rules`

Explain it in the terminal with `smelt explain layout/redundant-comment`.
