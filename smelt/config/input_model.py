from pydantic import BaseModel, ConfigDict


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FrozenInputModel(InputModel):
    model_config = ConfigDict(frozen=True)
