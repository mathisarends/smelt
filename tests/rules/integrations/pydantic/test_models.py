from pathlib import Path

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import MEMBER_BOUNDARIES, codes_at, violations, write_project


def _records(tmp_path: Path, consumer: str) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
            "app/__init__.py": "import pydantic\nfrom .records import Step\n",
            "app/records.py": """\
                from typing import TypedDict, NotRequired as Maybe
                class Step(TypedDict):
                    at: str
                    lamp: int
                class Patch(TypedDict):
                    at: str
                    lamp: "Maybe[int]"
                class Update(TypedDict, total=False):
                    at: str
                class Health(TypedDict):
                    ok: bool
                Data = TypedDict("Data", {"at": Maybe[str]})
                """,
            "app/consumer.py": consumer,
        },
    )


def test_only_read_records_with_required_keys_need_a_model(tmp_path: Path) -> None:
    root = _records(
        tmp_path,
        """\
        from .records import Data, Health, Patch, Step, Update
        import json
        def display(step: Step, patch: Patch, update: Update, data: Data):
            report: Health = {"ok": True}
            return step["at"], patch["at"], update["at"], data["at"], json.dumps(report)
        """,
    )

    [finding] = violations(root, CheckOptions(select=("pydantic/prefer-model",)))

    assert finding.expected == {"name": "Step", "kind": "class"}
    assert "app/consumer.py:5" in (finding.hint or "")
    assert "at" in (finding.hint or "")


@pytest.mark.parametrize(
    "expression",
    [
        "def read(step: 'Action'): return step['at']",
        "def read(step: Action | None): return step['at'] if step else None",
        "def read():\n    step: Action = build()\n    return step['lamp']",
        "def read(): return Action(at='10', lamp=1)['lamp']",
        "def read(steps: Sequence[Action]):\n    for step in steps: print(step['at'])",
        "def read(steps: list[Action]): return [s['at'] for s in steps]",
        "def read(steps: dict[str, Action]): return steps['first']['at']",
        "def make() -> Action: ...\ndef read(): return make()['at']",
        "async def make() -> Action: ...\nasync def read(): return (await make())['at']",
    ],
)
def test_field_reads_follow_typed_values(tmp_path: Path, expression: str) -> None:
    root = _records(
        tmp_path,
        "from app import Step as Action\nfrom typing import Sequence\n" + expression,
    )

    [finding] = violations(root, CheckOptions(select=("pydantic/prefer-model",)))

    assert finding.expected == {"name": "Step", "kind": "class"}


@pytest.mark.parametrize(
    "mapping_use",
    [
        "send(**record)",
        "{**record}",
        "record.items()",
        "record.keys()",
        "record.values()",
        "record.get('at')",
        "record.update(at='later')",
        "record['at'] = 'later'",
        "'at' in record",
        "record[key]",
        "record | {'at': 'later'}",
        "dict(record)",
        "len(record)",
        "isinstance(record, dict)",
        "(record or {}).get('at')",
    ],
)
def test_mapping_use_in_another_module_protects_a_read_record(
    tmp_path: Path, mapping_use: str
) -> None:
    root = _records(
        tmp_path, "from app import Step\ndef read(s: Step): return s['at']\n"
    )
    write_project(
        root,
        {
            "app/send.py": f"from app import Step\ndef send(record: Step): {mapping_use}\n"
        },
    )

    assert violations(root, CheckOptions(select=("pydantic/prefer-model",))) == []


@pytest.mark.parametrize(
    "change",
    ["headers['new'] = 'v'", "del headers['old']", "headers.update(values)"],
)
def test_mutating_a_callers_nested_mapping_keeps_the_record(
    tmp_path: Path, change: str
) -> None:
    source = (
        "from typing import Optional, TypedDict\n"
        "class Request(TypedDict):\n    headers: dict[str, str]\n"
        "def callback(request: Optional[Request], values):\n"
        "    if request is None: return\n"
        "    headers = request['headers']\n"
    )
    root = _records(tmp_path, source + f"    {change}\n")
    selected = CheckOptions(select=("pydantic/prefer-model",))

    assert violations(root, selected) == []
    write_project(root, {"app/consumer.py": source + "    return headers\n"})
    [finding] = violations(root, selected)
    assert finding.expected == {"name": "Request", "kind": "class"}


def test_protocol_results_and_unproven_reads_do_not_require_conversion(
    tmp_path: Path,
) -> None:
    root = _records(
        tmp_path,
        """\
        from app import Step
        from app.records import Health
        from typing import Protocol
        class Client(Protocol):
            def describe(self) -> Step: ...
        def read(s: Step, h: Health):
            print(s['at'], h['unknown'])
            h = other()
            return h['ok']
        """,
    )

    assert violations(root, CheckOptions(select=("pydantic/prefer-model",))) == []


@pytest.mark.parametrize(
    "mapping_use",
    [
        pytest.param("STEP: Step = load()\ndef send(): return {**STEP}", id="constant"),
        pytest.param(
            "class Sender:\n"
            "    def __init__(self, step: Step): self.step = step\n"
            "    def send(self): return self.step.items()",
            id="attribute",
        ),
        pytest.param(
            "def send(step: Step):\n    def apply(): return {**step}\n    return apply",
            id="closure",
        ),
        pytest.param(
            "def send(steps: dict[str, list[Step]]):\n"
            "    for step in steps['first']: print({**step})",
            id="nested-container",
        ),
        pytest.param(
            "def send(step: Step | list[str]): return step.items()", id="union"
        ),
        pytest.param(
            "from collections.abc import Mapping\n"
            "def dump(value: Mapping[str, object]): ...\n"
            "def send(step: Step): dump(value=step)",
            id="mapping-parameter",
        ),
    ],
)
def test_mapping_use_counts_wherever_the_record_arrives(
    tmp_path: Path, mapping_use: str
) -> None:
    source = "from app import Step\ndef read(s: Step): return s['at']\n"
    root = _records(tmp_path, f"{source}{mapping_use}\n")

    assert violations(root, CheckOptions(select=("pydantic/prefer-model",))) == []


@pytest.mark.parametrize(
    "use",
    [
        "def count(steps: dict[str, list[Step]]): return steps.items(), len(steps)",
        "def show(value: object): ...\ndef send(step: Step): show(step)",
        "def pick(steps: dict[str, dict[str, Step]]): return pack(steps.get('a', {}))\n"
        "def pack(steps: dict[str, Step]) -> dict[str, Step]: return dict(steps)",
        "def shadow(step: Step, steps):\n"
        "    [step for step in steps]\n    return step['lamp']",
    ],
    ids=[
        "container-methods",
        "open-parameter",
        "inner-container",
        "comprehension-name",
    ],
)
def test_uses_beside_the_record_do_not_hide_a_field_read(
    tmp_path: Path, use: str
) -> None:
    source = "from app import Step\ndef read(s: Step): return s['at']\n"
    root = _records(tmp_path, f"{source}{use}\n")

    [finding] = violations(root, CheckOptions(select=("pydantic/prefer-model",)))

    assert finding.expected == {"name": "Step", "kind": "class"}


@pytest.mark.parametrize(
    "client",
    [
        "class Client(Protocol):\n    def get(self) -> tuple[Step, int]: ...",
        "class Client(Protocol):\n    step: Step",
        "class Page(TypedDict, total=False):\n    steps: list[Step]\n"
        "class Client(Protocol):\n    async def get(self) -> Page: ...",
    ],
    ids=["tuple", "attribute", "nested-response"],
)
def test_everything_a_protocol_supplies_stays_a_mapping(
    tmp_path: Path, client: str
) -> None:
    source = (
        "from app import Step\nfrom typing import Protocol, TypedDict\n"
        "def read(s: Step): return s['at']\n"
    )
    root = _records(tmp_path, f"{source}{client}\n")

    assert violations(root, CheckOptions(select=("pydantic/prefer-model",))) == []


def test_only_selected_input_packages_review_typed_dicts(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """\
                version: 5
                project: {root_packages: [app]}
                overrides:
                  inputs:
                    match: app.inputs
                    rules: {pydantic/prefer-model: on}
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

                def label(user: User, address: Address):
                    return user["name"], address["city"]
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
                "version: 5\nproject: {root_packages: [app]}\n"
                "rules: {pydantic/prefer-model: on}\n"
            ),
            "app/__init__.py": "from .fields import References\n",
            "app/fields.py": (
                "import pydantic\n"
                "from typing import TypedDict\n"
                "References = TypedDict('References', {'$ref': str})\n"
                "class Options(TypedDict, total=False):\n    name: str\n"
                "class Request(TypedDict):\n    path: str\n"
                "def read(request: Request): return request['path']\n"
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
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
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
                version: 5
                project: {root_packages: [app]}
                overrides:
                  - match: app.inputs
                    rules: {pydantic/prefer-model: on}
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
                def read(user: UserInput, local: Local, remote: Remote):
                    return user['name'], local['retry'], remote['path']
                """,
            "app/inputs/other.py": """\
                from typing import TypedDict
                class RunOptions(TypedDict): name: str
                def read(options: RunOptions): return options['name']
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
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
            "app/__init__.py": """\
                from typing import TypedDict
                class Options(TypedDict): name: str
                def read(options: Options): return options['name']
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
                class Options(TypedDict): name: str
                def read(options: Options): return options['name']
                """,
            "services/api/src/api/model.py": """\
                from typing import TypedDict
                class Options(TypedDict): name: str
                def read(options: Options): return options['name']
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
                version: 5
                project: {root_packages: [app, tools]}
                rules: {pydantic/prefer-model: on}
                """,
            "app/__init__.py": "",
            "app/models.py": """\
                from typing import TypedDict
                class Payload(TypedDict):
                    name: str
                def read(payload: Payload): return payload["name"]
                """,
            "app/validation.py": "import pydantic.dataclasses\n",
            "tools/__init__.py": "",
            "tools/recipe.py": """\
                from typing import TypedDict
                class Counts(TypedDict):
                    positive: int
                def read(counts: Counts): return counts["positive"]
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
                version: 5
                project: {root_packages: [app]}
                rules: {pydantic/prefer-model: on}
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
                    print(clips["positive"])
                    return ClipCounts(**clips)
                """,
            "app/open.py": """\
                from typing import TypedDict


                class Extra(TypedDict):
                    name: str


                def forward(**options): ...


                def send(extra: Extra) -> None:
                    print(extra["name"])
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
        ("pydantic/prefer-model", "app/plain.py", 4),
    ]


def test_only_the_nearest_package_decides_whether_pydantic_is_imported(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """\
                version: 5
                project: {root_packages: [app]}
                rules: {pydantic/prefer-model: on}
                """,
            "app/__init__.py": "",
            "app/generator/__init__.py": "",
            "app/generator/schemas.py": "from pydantic import BaseModel\n",
            "app/generator/records.py": """\
                from typing import TypedDict
                class Entry(TypedDict): name: str
                def read(entry: Entry): return entry["name"]
                """,
            "app/transports/__init__.py": """\
                from typing import TypedDict
                class Options(TypedDict): name: str
                def read(options: Options): return options["name"]
                """,
            "app/transports/messages.py": """\
                from typing import TypedDict
                class Command(TypedDict): name: str
                def read(command: Command): return command["name"]
                """,
            "app/clients/__init__.py": "",
            "app/clients/payloads.py": """\
                from typing import TypedDict
                class Payload(TypedDict): name: str
                def read(payload: Payload): return payload["name"]
                """,
            "app/clients/http/__init__.py": "",
            "app/clients/http/models.py": "import pydantic\n",
        },
    )
    assert codes_at(violations(root)) == [
        ("pydantic/prefer-model", "app/clients/payloads.py", 2),
        ("pydantic/prefer-model", "app/generator/records.py", 2),
    ]
