from pydantic import BaseModel, ConfigDict


class InputModel(BaseModel):
    """Reject unknown fields in documents read by Smelt."""

    model_config = ConfigDict(extra="forbid")


class FrozenInputModel(InputModel):
    """An input model whose instances cannot change after validation."""

    model_config = ConfigDict(frozen=True)
