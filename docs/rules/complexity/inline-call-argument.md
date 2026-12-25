# complexity/inline-call-argument

An awaited result, eager comprehension, builtin reduction or conditional expression that spans more than one line is passed directly as a call argument.

- **Category:** complexity
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Bind awaited results, comprehensions, builtin reductions and conditional expressions that span more than one line to a local name before passing them as arguments

## Why

Naming an intermediate value before passing it on separates the suspension point, collection transformation or decision from the construction or call that consumes it, and gives the value a name in tracebacks and debuggers. This opt-in syntax review reports a direct positional or named keyword argument in production code. It covers await expressions (including nested forms such as await f(await g())), list, set and dict comprehensions (even when complexity/excess-comprehension-steps accepts their internal logic), an unshadowed builtin all, any, max, min, sorted or sum reducing a generator (name the whole reduction so the generator stays lazy) and a conditional expression (`a if test else b`) that spans more than one line in the source as written. A conditional expression on one line is not reported, whatever its length; enclosing parentheses do not count towards its lines. It applies to any call without inferring constructors or runtime types and reports each argument once. Plain awaits, return await, named values, other calls and attribute reads, generator expressions passed directly, starred arguments and values nested inside another argument expression are outside scope. Arguments within lambdas, comprehensions, conditional expressions, boolean operators, while conditions, chained comparisons and assert messages are skipped because extraction would change when or how often they run. Tests are excluded.

## Bad

```python
async def to_response(browser, result):
    return Response(
        text=await browser.clipboard.read(),
        users=[to_user(user) for user in result.users],
        active=sum(user.active for user in result.users),
        retry_at=result.schedule.next_attempt_at
        if result.schedule.status == "waiting_for_retry"
        else None,
    )
```

## Good

```python
async def to_response(browser, result):
    text = await browser.clipboard.read()
    users = [to_user(user) for user in result.users]
    active = sum(user.active for user in result.users)
    retry_at = (
        result.schedule.next_attempt_at
        if result.schedule.status == "waiting_for_retry"
        else None
    )
    return Response(text=text, users=users, active=active, retry_at=retry_at)
```

## How to fix

Assign the value to a local variable in the statement before the call and pass that variable; a named keyword supplies a suggested variable name only if the module does not already bind or read it. Bind a conditional expression whole, with its test and both branches. Preserve the callable lookup, argument evaluation order, guards and suspension points: moving an argument before the call, a conditional expression included, can evaluate it before earlier arguments or the callable itself. Do not eagerly materialize generator expressions. No automatic rewrite is performed. Enable complexity/inline-call-argument under rules at the root or in a package override. Reasoned inline suppressions are supported.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain complexity/inline-call-argument`.
