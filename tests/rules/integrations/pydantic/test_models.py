from pathlib import Path

from smelt.engine.check import CheckOptions
from tests.helpers import MEMBER_BOUNDARIES, codes_at, violations, write_project


def test_only_selected_input_packages_review_typed_dicts(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """\
                version: 3
                project: {root_packages: [app]}
                overrides:
                  inputs:
                    match: app.inputs
                    rules: {pydantic/prefer-model: hint}
                """,
            "app/__init__.py": "from typing import TypedDict\nclass Options(TypedDict): ...\n",
            "app/inputs/__init__.py": """\
                from typing_extensions import TypedDict as Record
                import typing as t
                from pydantic import BaseModel
                from dataclasses import dataclass

                class User(Record):
                    name: str

                Address = t.TypedDict("Address", {"city": str})
                class Validated(BaseModel):
                    name: str

                @dataclass
                class Internal:
                    name: str
                """,
        },
    )
    found = violations(root)
    assert codes_at(found) == [
        ("pydantic/prefer-model", "app/inputs/__init__.py", 6),
        ("pydantic/prefer-model", "app/inputs/__init__.py", 9),
    ]
    assert found[0].expected == {"name": "User", "kind": "class"}
    assert found[1].expected == {"name": "Address", "kind": "functional"}


def test_keep_typed_dict_bases_used_to_compose_mapping_contracts(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 4\nproject: {root_packages: [app]}\n"
                "rules: {pydantic/prefer-model: on}\n"
            ),
            "app/__init__.py": "from .fields import References\n",
            "app/fields.py": (
                "import pydantic\n"
                "from typing import TypedDict\n"
                "References = TypedDict('References', {'$ref': str})\n"
                "class Options(TypedDict, total=False):\n    name: str\n"
                "class Request(TypedDict):\n    path: str\n"
            ),
            "app/messages.py": (
                "from app import References as Refs\n"
                "from .fields import Options\n"
                "class Document(Options, Refs): ...\n"
            ),
        },
    )

    (finding,) = violations(root)
    assert finding.expected == {"name": "Request", "kind": "class"}


def test_shadowed_and_foreign_constructors_stay_quiet(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\n",
            "app/__init__.py": """\
                from typing import TypedDict
                from other import TypedDict as Local
                TypedDict = custom
                class Input(TypedDict): ...
                Options = Local("Options", {"key": str})
                """,
        },
    )
    assert violations(root, CheckOptions(select=("pydantic/prefer-model",))) == []


def test_keyword_contracts_exempt_only_the_resolved_declarations(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """\
                version: 4
                project: {root_packages: [app]}
                overrides:
                  - match: app.inputs
                    rules: {pydantic/prefer-model: hint}
                """,
            "app/__init__.py": "",
            "app/inputs/__init__.py": "from pydantic import BaseModel\n",
            "app/inputs/options.py": """\
                from typing import TypedDict, Unpack
                class RunOptions(TypedDict, total=False):
                    timeout: float
                class UserInput(TypedDict):
                    name: str
                Local = TypedDict("Local", {"retry": bool})
                def send(**fields: Unpack[Local]): ...
                Remote = TypedDict("Remote", {"path": str})
                """,
            "app/inputs/other.py": """\
                from typing import TypedDict
                class RunOptions(TypedDict): ...
                """,
            "app/agent.py": """\
                from typing import Unpack as Expand
                import typing_extensions as te
                from app.inputs.options import RunOptions as Options
                from .inputs import options as opts
                def run(**options: Expand[Options]): ...
                class Agent:
                    async def call(self, **kw: te.Unpack[opts.Remote]): ...
                """,
        },
    )
    assert codes_at(violations(root)) == [
        ("pydantic/prefer-model", "app/inputs/options.py", 4),
        ("pydantic/prefer-model", "app/inputs/other.py", 2),
    ]


def test_uncertain_or_non_keyword_uses_do_not_exempt_declarations(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 4\nproject: {root_packages: [app]}\n",
            "app/__init__.py": """\
                from typing import TypedDict
                class Options(TypedDict): ...
                """,
            "app/validation.py": "import pydantic\n",
            "app/other.py": """\
                from app import Options
                from typing import Unpack
                from other import Unpack as Foreign
                def regular(arg: Unpack[Options], *args: Unpack[Options]): ...
                def unrelated(**kw: Foreign[Options]): ...
                def unknown(**kw: Unpack[missing.Options]): ...
                """,
            "app/rebound.py": """\
                from app import Options
                from typing import Unpack
                Options = another
                def send(**kw: Unpack[Options]): ...
                """,
            "app/shadow.py": """\
                from app import Options
                from typing import Unpack
                def outer(Unpack):
                    def send(**kw: Unpack[Options]): ...
                """,
        },
    )
    assert codes_at(
        violations(root, CheckOptions(select=("pydantic/prefer-model",)))
    ) == [
        ("pydantic/prefer-model", "app/__init__.py", 2),
    ]


def test_workspace_keeps_same_named_contracts_separate(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            **MEMBER_BOUNDARIES,
            "packages/core/src/core/validation.py": "import pydantic\n",
            "services/api/src/api/validation.py": "import pydantic\n",
            "packages/core/src/core/model.py": """\
                from typing import TypedDict
                class Options(TypedDict): ...
                """,
            "services/api/src/api/model.py": """\
                from typing import TypedDict
                class Options(TypedDict): ...
                """,
            "services/api/src/api/http.py": """\
                import core.model
                from typing_extensions import Unpack
                def run(**fields: "Unpack[core.model.Options]"): ...
                """,
        },
    )
    selected = CheckOptions(select=("pydantic/prefer-model",))
    assert codes_at(violations(root, selected)) == [
        ("pydantic/prefer-model", "services/api/src/api/model.py", 2),
    ]
    write_project(root, {"services/api/src/api/http.py": "import core.model\n"})
    assert codes_at(violations(root, selected)) == [
        ("pydantic/prefer-model", "packages/core/src/core/model.py", 2),
        ("pydantic/prefer-model", "services/api/src/api/model.py", 2),
    ]


def test_packages_without_pydantic_imports_keep_typed_dicts(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """\
                version: 4
                project: {root_packages: [app, tools]}
                rules: {pydantic/prefer-model: error}
                """,
            "app/__init__.py": "",
            "app/models.py": """\
                from typing import TypedDict
                class Payload(TypedDict):
                    name: str
                """,
            "app/validation.py": "import pydantic.dataclasses\n",
            "tools/__init__.py": "",
            "tools/recipe.py": """\
                from typing import TypedDict
                class Counts(TypedDict):
                    positive: int
                """,
        },
    )
    assert codes_at(violations(root)) == [
        ("pydantic/prefer-model", "app/models.py", 2),
    ]


def test_typed_dicts_unpacked_into_declared_callees_are_exempt(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """\
                version: 4
                project: {root_packages: [app]}
                rules: {pydantic/prefer-model: error}
                """,
            "app/__init__.py": "from pydantic import BaseModel\n",
            "app/recipe.py": """\
                from dataclasses import dataclass
                from typing import TypedDict


                @dataclass(frozen=True, slots=True)
                class ClipCounts:
                    positive: int
                    negative: int


                class _ClipFields(TypedDict):
                    positive: int
                    negative: int


                def counts(clips: _ClipFields) -> ClipCounts:
                    return ClipCounts(**clips)
                """,
            "app/open.py": """\
                from typing import TypedDict


                class Extra(TypedDict):
                    name: str


                def forward(**options): ...


                def send(extra: Extra) -> None:
                    forward(**extra)
                """,
            "app/plain.py": """\
                from typing import TypedDict


                class Summary(TypedDict):
                    total: int


                def total(summary: Summary) -> int:
                    return summary["total"]
                """,
        },
    )
    assert codes_at(violations(root)) == [
        ("pydantic/prefer-model", "app/open.py", 4),
        ("pydantic/prefer-model", "app/plain.py", 4),
    ]


def test_only_the_nearest_package_decides_whether_pydantic_is_imported(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """\
                version: 4
                project: {root_packages: [app]}
                rules: {pydantic/prefer-model: error}
                """,
            "app/__init__.py": "",
            "app/generator/__init__.py": "",
            "app/generator/schemas.py": "from pydantic import BaseModel\n",
            "app/generator/records.py": """\
                from typing import TypedDict
                class Entry(TypedDict): ...
                """,
            "app/transports/__init__.py": """\
                from typing import TypedDict
                class Options(TypedDict): ...
                """,
            "app/transports/messages.py": """\
                from typing import TypedDict
                class Command(TypedDict): ...
                """,
            "app/clients/__init__.py": "",
            "app/clients/payloads.py": """\
                from typing import TypedDict
                class Payload(TypedDict): ...
                """,
            "app/clients/http/__init__.py": "",
            "app/clients/http/models.py": "import pydantic\n",
        },
    )
    assert codes_at(violations(root)) == [
        ("pydantic/prefer-model", "app/clients/payloads.py", 2),
        ("pydantic/prefer-model", "app/generator/records.py", 2),
    ]
