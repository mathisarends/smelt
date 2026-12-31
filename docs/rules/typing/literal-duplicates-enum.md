# typing/literal-duplicates-enum

A multi-value Literal type repeats the values of a project StrEnum.

- **Category:** typing
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Annotate with the StrEnum instead of repeating its values in a Literal
- **Smell:** One value set has two definitions that can drift apart.
- **No smell:** A Literal can share the spelling of an unrelated enum. Suppress it with that reason.
- **Fix:** Annotate with the listed enum, or with Literal[Enum.MEMBER] for one variant.

## Why

An enum and a Literal that list the same strings are two definitions of one value set. A value added to the enum is missing from the Literal until someone notices, and callers convert between the two with .value or raw strings. The rule reports a Literal of two or more strings that exactly matches the values of a StrEnum in the same root package, once per file and value set. The declared layers, features and package contracts must permit that reference. Subsets, single-value Literals, other enum types and test files are excluded. Equal values can still name unrelated concepts.

## Bad

```python
from enum import StrEnum
from typing import Literal

class OrderSide(StrEnum):
    BUY = "buy"
    SELL = "sell"

def fee(side: Literal["buy", "sell"]) -> int:
    return 1 if side == "buy" else 2
```

## Good

```python
from enum import StrEnum

class OrderSide(StrEnum):
    BUY = "buy"
    SELL = "sell"

def fee(side: OrderSide) -> int:
    return 1 if side is OrderSide.BUY else 2
```

## How to fix

Annotate with the enum when both describe the same concept; validation frameworks such as Pydantic still accept the raw strings at the boundary. Keep the Literal where the enum cannot be imported without breaking a boundary, or where the values only coincide, and suppress that finding with the reason.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain typing/literal-duplicates-enum`.
