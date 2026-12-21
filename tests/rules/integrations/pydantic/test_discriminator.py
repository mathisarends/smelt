from pathlib import Path

import pytest

from smelt.config import ConfigError, load_config
from tests.helpers import codes_at, violations, write_project

_RULE = "pydantic/discriminator-name-convention"
_CONFIG = "version: 4\nproject: {root_packages: [app]}\n"


def test_only_configured_union_fields_have_a_preferred_name(tmp_path: Path) -> None:
    source = """\
        from typing import Annotated as A, Union
        import pydantic as p
        from pydantic import Field as F
        Event = A[Start | Stop, F(discriminator="kind")]
        class Events(p.BaseModel):
            event: Union[Start, Stop] = p.Field(discriminator="type")
            other: str = F(discriminator="kind")
        Dynamic = A[Start | Stop, F(discriminator=choose)]
        Callable = A[Start | Stop, F(discriminator=choose())]
        Other = A[Start | Stop, unrelated.Field(discriminator="other")]
        """
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": source,
            "app/legacy/__init__.py": source,
            "app/shadow.py": "from typing import Annotated\nfrom pydantic import Field\nField = other\nX = Annotated[A | B, Field(discriminator='tag')]\n",
        },
    )
    assert violations(root) == []
    write_project(
        root,
        {
            "smelt.yml": _CONFIG
            + "style: {discriminator_name: type}\noverrides:\n  legacy:\n    match: app.legacy\n    style: {discriminator_name: kind}\n"
        },
    )
    found = violations(root)
    assert codes_at(found) == [
        (_RULE, "app/__init__.py", 4),
        (_RULE, "app/legacy/__init__.py", 6),
    ]
    assert found[0].expected == {"actual": "kind", "discriminator_name": "type"}


@pytest.mark.parametrize("name", ["class", "not-a-field", ""])
def test_discriminator_names_must_be_python_identifiers(
    tmp_path: Path, name: str
) -> None:
    root = write_project(
        tmp_path, {"smelt.yml": _CONFIG + f"style: {{discriminator_name: '{name}'}}\n"}
    )
    with pytest.raises(
        ConfigError, match="discriminator_name must be a Python identifier"
    ):
        load_config(root / "smelt.yml")
