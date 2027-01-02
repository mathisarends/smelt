from pathlib import Path

import pytest

from smelt.diagnostics.comparison import new_findings
from smelt.engine.check import CheckOptions
from smelt.engine.snippets import snippet_reader
from tests.helpers import check, comparison_keys, violations, write_project

OPTIONS = CheckOptions(select=("complexity/excess-attribute-depth",))
BASE_CONFIG = "version: 5\nproject: {root_packages: [app]}\n"
CONFIG = BASE_CONFIG + "rules: {complexity/excess-attribute-depth: on}\n"


def _project(tmp_path: Path, source: str, config: str = CONFIG) -> Path:
    return write_project(
        tmp_path,
        {"smelt.yml": config, "app/__init__.py": "", "app/control.py": source},
    )


def test_repeated_navigation_reports_one_finding_per_whole_call(tmp_path: Path) -> None:
    source = "class Controller:\n    def run(self, width, height):\n        aim = self.browser.input.motor().aim(width, height)\n        motor = self.browser.input.motor()\n"
    root = _project(tmp_path, source)
    before = (root / "app/control.py").read_bytes()

    found = violations(root)

    assert [(v.code, v.line, v.column) for v in found] == [
        ("complexity/excess-attribute-depth", 3, 15),
        ("complexity/excess-attribute-depth", 4, 17),
    ]
    assert found[0].expected == {
        "class": "Controller",
        "method": "run",
        "callable": "self.browser.input.motor().aim",
        "stored_path": "self.browser.input",
        "stored_depth": 2,
        "automatic_rewrite": False,
        "review_required": True,
        "namespace_evidence": {
            "status": "unproven",
            "root_type": None,
            "unresolved_path": "self.browser",
            "unresolved_type": None,
        },
    }
    assert (root / "app/control.py").read_bytes() == before


@pytest.mark.parametrize(
    ("source", "root_type", "unresolved_path", "unresolved_type"),
    [
        (
            "from sdk import Client as API\nclass Controller:\n    def __init__(self, api: API): self.api = api\n    def run(self): self.api.chat.completions.create()",
            "sdk.Client",
            "self.api",
            "sdk.Client",
        ),
        (
            "from dataclasses import dataclass\nclass Service: pass\n@dataclass\nclass State:\n    service: Service\nclass Controller:\n    state: State\n    def run(self): self.state.service.run()",
            "app.control.State",
            "self.state.service",
            "app.control.Service",
        ),
    ],
)
def test_unproven_namespaces_include_evidence_for_agent_review(
    tmp_path: Path,
    source: str,
    root_type: str,
    unresolved_path: str,
    unresolved_type: str,
) -> None:
    [finding] = violations(_project(tmp_path, source))

    assert finding.expected is not None
    assert finding.expected["review_required"] is True
    assert finding.expected["automatic_rewrite"] is False
    assert finding.expected["namespace_evidence"] == {
        "status": "unproven",
        "root_type": root_type,
        "unresolved_path": unresolved_path,
        "unresolved_type": unresolved_type,
    }
    assert finding.hint is not None
    assert "public API contract" in finding.hint


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            "import sdk as api\nclass Controller:\n    def __init__(self): self.api = api\n    def run(self): self.api.chat.completions.create()",
            id="imported-module",
        ),
        pytest.param(
            "from types import ModuleType as Module\nclass Controller:\n    def __init__(self, api: Module): self.api = api\n    def run(self): self.api.chat.completions.create()",
            id="module-annotation",
        ),
        pytest.param(
            "from types import SimpleNamespace as NS\nclass Controller:\n    def __init__(self): self.api = NS(chat=NS(completions=NS()))\n    def run(self): self.api.chat.completions.create()",
            id="namespace-annotation",
        ),
        pytest.param(
            "from dataclasses import dataclass as record\n@record\nclass State:\n    calls: list[str]\nclass Controller:\n    def __init__(self, state: State): self.state = state\n    def run(self): self.state.calls.append('run')",
            id="dataclass-collection",
        ),
        pytest.param(
            "class Service:\n    name: str\nclass Controller:\n    def __init__(self, service: Service): self.service = service\n    def run(self): self.service.name.strip()",
            id="service-string",
        ),
        pytest.param(
            "from collections.abc import Mapping\nclass Service:\n    labels: Mapping[str, str]\nclass Controller:\n    def __init__(self, service: Service): self.service = service\n    def run(self): self.service.labels.get('run')",
            id="service-read-only-mapping",
        ),
        pytest.param(
            "from dataclasses import dataclass\n@dataclass\nclass State:\n    path: str\nclass Controller:\n    state: 'State | None'\n    def run(self): self.state.path.removesuffix('.py').replace('/', '.')",
            id="dataclass-string",
        ),
        pytest.param(
            "from pathlib import Path\nclass Controller:\n    path: Path\n    def run(self): self.path.parent.mkdir(parents=True)",
            id="path-parent",
        ),
        pytest.param(
            "import subprocess as processes\nclass Controller:\n    def __init__(self): self.process = processes.Popen([])\n    def run(self): self.process.stdin.write(b'run')",
            id="subprocess-stream",
        ),
        pytest.param(
            "from dataclasses import dataclass\nfrom functools import cached_property\n@dataclass\nclass State:\n    calls: list[str]\nclass Controller:\n    @cached_property\n    def state(self) -> State: ...\n    def run(self): self.state.calls.append('run')",
            id="cached-property",
        ),
    ],
)
def test_statically_evidenced_namespaces_and_value_apis_are_allowed(
    tmp_path: Path, source: str
) -> None:
    assert violations(_project(tmp_path, source), OPTIONS) == []


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            "class Controller:\n    def run(self): self.api.chat.completions.create()",
            id="unknown-receiver",
        ),
        pytest.param(
            "class Service:\n    calls: list[str]\nclass Controller:\n    def __init__(self, service: Service): self.service = service\n    def run(self): self.service.calls.append('run')",
            id="service-collection",
        ),
        pytest.param(
            "from dataclasses import dataclass\nclass Service: pass\n@dataclass\nclass State:\n    service: Service\nclass Controller:\n    state: State\n    def run(self): self.state.service.run()",
            id="nested-service",
        ),
        pytest.param(
            "from types import SimpleNamespace as NS\nclass Service: pass\nclass Controller:\n    def __init__(self): self.api = NS(service=Service())\n    def run(self): self.api.service.run()",
            id="namespace-service",
        ),
        pytest.param(
            "import sdk as api\napi = object()\nclass Controller:\n    def __init__(self): self.api = api\n    def run(self): self.api.chat.run()",
            id="rebound-import",
        ),
        pytest.param(
            "import sdk as api\nclass Controller:\n    def __init__(self, api): self.api = api\n    def run(self): self.api.chat.run()",
            id="shadowing-parameter",
        ),
        pytest.param(
            "import sdk as api\nclass Controller:\n    def __init__(self):\n        api = service\n        self.api = api\n    def run(self): self.api.chat.run()",
            id="local-rebinding",
        ),
        pytest.param(
            "import sdk as api\nclass Controller:\n    def __init__(self): self.api = api\n    def change(self, service): self.api = service\n    def run(self): self.api.chat.run()",
            id="reassigned-attribute",
        ),
        pytest.param(
            "from types import SimpleNamespace as NS\nclass Controller:\n    def __init__(self, NS): self.api = NS(chat=NS())\n    def run(self): self.api.chat.run()",
            id="overwritten-namespace",
        ),
        pytest.param(
            "from types import ModuleType\nclass Controller:\n    @staticmethod\n    def prepare(other): other.api: ModuleType\n    def run(self): self.api.chat.run()",
            id="other-receiver",
        ),
        pytest.param(
            "import sdk as api\nclass Controller:\n    def __init__(self):\n        self = other\n        self.api = api\n    def run(self): self.api.chat.run()",
            id="rebound-self",
        ),
    ],
)
def test_namespace_spelling_services_shadowing_and_rebinding_do_not_exempt_calls(
    tmp_path: Path, source: str
) -> None:
    assert len(violations(_project(tmp_path, source), OPTIONS)) == 1


@pytest.mark.parametrize(
    "expression",
    [
        "self.motor.aim(width, height)",
        "self.aim(width, height)",
        "self.browser.input.settings",
        "self.builder.with_width(width).with_height(height).build()",
        "package.browser.input.motor()",
        "getattr(self.browser.input, 'motor')()",
        "lambda: self.browser.input.motor()",
        "[self.browser.input.motor() for item in items]",
        "def helper(self):\n            self.browser.input.motor()",
    ],
)
def test_direct_collaborators_data_and_uncertain_navigation_are_allowed(
    tmp_path: Path, expression: str
) -> None:
    source = f"class Controller:\n    def run(self):\n        {expression}\n"
    assert violations(_project(tmp_path, source), OPTIONS) == []


@pytest.mark.parametrize(
    "source",
    [
        "class Controller:\n    async def run(this, /):\n        await this.browser.input.motor().aim()",
        "class Controller:\n    def run(self):\n        if ready:\n            self.browser.input.motor()",
        "class Outer:\n    def run(self):\n        class Inner:\n            def run(this):\n                this.browser.input.motor()",
    ],
)
def test_async_positional_receivers_control_flow_and_nested_classes(
    tmp_path: Path, source: str
) -> None:
    [finding] = violations(_project(tmp_path, source), OPTIONS)
    assert finding.code == "complexity/excess-attribute-depth"


@pytest.mark.parametrize(
    "decorator", ["staticmethod", "classmethod", "property", "custom"]
)
def test_decorated_methods_are_excluded(tmp_path: Path, decorator: str) -> None:
    source = f"class Controller:\n    @{decorator}\n    def run(self):\n        self.browser.input.motor()"
    assert violations(_project(tmp_path, source), OPTIONS) == []


@pytest.mark.parametrize("name", ["__new__", "__init_subclass__", "__class_getitem__"])
def test_implicit_class_and_static_methods_are_excluded(
    tmp_path: Path, name: str
) -> None:
    source = (
        f"class Controller:\n    def {name}(cls):\n        cls.browser.input.motor()"
    )
    assert violations(_project(tmp_path, source), OPTIONS) == []


@pytest.mark.parametrize(
    "binding",
    [
        "self = other",
        "import other as self",
        "def self(): pass",
        "class self: pass",
        "try:\n            run()\n        except Error as self: pass",
        "match item:\n            case {'receiver': self}: pass",
    ],
)
def test_rebound_receiver_is_not_assumed_to_be_the_instance(
    tmp_path: Path, binding: str
) -> None:
    source = f"class Controller:\n    def run(self):\n        {binding}\n        self.browser.input.motor()"
    assert violations(_project(tmp_path, source), OPTIONS) == []


def test_module_functions_are_not_assumed_to_be_instance_methods(
    tmp_path: Path,
) -> None:
    source = "def run(self):\n    self.browser.input.motor()"
    assert violations(_project(tmp_path, source), OPTIONS) == []


def test_nested_arguments_are_checked_without_duplicate_receiver_findings(
    tmp_path: Path,
) -> None:
    source = "class Controller:\n    def run(self):\n        self.browser.input.motor(self.other.state.read()).aim(self.metrics.clock.tick())"
    found = violations(_project(tmp_path, source), OPTIONS)
    assert len(found) == 3
    assert {v.expected["stored_path"] for v in found if v.expected} == {
        "self.browser.input",
        "self.other.state",
        "self.metrics.clock",
    }


@pytest.mark.parametrize(
    ("expression", "depth", "expected_findings"),
    [
        pytest.param("self.platform.browser.input.motor()", 3, 1, id="deep-chain"),
        pytest.param(
            "self.browser.input.motor().aim().finish()", 2, 1, id="fluent-call"
        ),
        pytest.param("wrap(self.browser.input.motor())", 2, 1, id="wrapped-call"),
        pytest.param(
            "self.browser.input.motor(width=self.options.values.read())",
            2,
            2,
            id="nested-keyword",
        ),
    ],
)
def test_deeper_chains_wrappers_and_keyword_arguments(
    tmp_path: Path, expression: str, depth: int, expected_findings: int
) -> None:
    source = f"class Controller:\n    def run(self):\n        {expression}"
    found = violations(_project(tmp_path, source), OPTIONS)
    assert len(found) == expected_findings
    assert found[0].expected is not None
    assert found[0].expected["stored_depth"] == depth


def test_explicit_selection_enables_the_opt_in_rule(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "class Controller:\n    def run(self):\n        self.browser.input.motor()",
        BASE_CONFIG,
    )
    assert violations(root) == []
    [finding] = violations(
        root, CheckOptions(select=("complexity/excess-attribute-depth",))
    )
    assert finding.rule == "complexity/excess-attribute-depth"


def test_closest_package_override_is_respected(tmp_path: Path) -> None:
    source = "class Controller:\n    def run(self):\n        self.browser.input.motor()"
    config = (
        BASE_CONFIG
        + """overrides:
  navigation: {match: app, rules: {complexity/excess-attribute-depth: on}}
  external: {match: app.external, rules: {complexity/excess-attribute-depth: 'off'}}
"""
    )
    root = _project(tmp_path, source, config)
    write_project(root, {"app/external/__init__.py": "", "app/external/api.py": source})
    [finding] = violations(root)
    assert finding.path == "app/control.py"


def test_inline_suppression_and_rule_off_are_respected(tmp_path: Path) -> None:
    source = "class Controller:\n    def run(self):\n        self.browser.input.motor()  # smelt: ignore[complexity/excess-attribute-depth] -- public SDK navigation\n"
    root = _project(tmp_path, source)
    outcome = check(root)
    assert outcome.report.violations == ()
    assert outcome.report.suppressed == 1
    write_project(root, {"smelt.yml": CONFIG.replace(": hint", ": 'off'")})
    assert violations(root, OPTIONS) == []


def test_new_occurrences_are_not_hidden_by_existing_comparison(tmp_path: Path) -> None:
    source = (
        "class Controller:\n    def run(self):\n        self.browser.input.motor()\n"
    )
    root = _project(tmp_path, source)
    initial = check(root)
    baseline = comparison_keys(
        initial.report.violations, snippet_reader(initial.context)
    )
    write_project(
        root, {"app/control.py": source + "        self.browser.input.motor()\n"}
    )
    after = check(root)
    new = new_findings(baseline, after.report.violations, snippet_reader(after.context))
    assert len(new) == 1


_SDK_SOURCE = (
    "from sdk import Client\n\n"
    "class Tabs:\n"
    "    def __init__(self, client: Client) -> None:\n"
    "        self.client = client\n\n"
    "    def close(self, target):\n"
    "        return self.client.target.close_target(target)\n"
)


@pytest.mark.parametrize(
    ("navigation", "reported"),
    [("", True), ("style: {navigation: {namespace_types: [sdk.Client]}}\n", False)],
)
def test_declared_namespace_types_exempt_sdk_domain_navigation(
    tmp_path: Path, navigation: str, reported: bool
) -> None:
    root = _project(tmp_path, _SDK_SOURCE, CONFIG + navigation)

    assert bool(violations(root, OPTIONS)) is reported


_FIELD_READER = """\
class Reader:
    def __init__(self, record: Record) -> None:
        self._record = record

    def read(self):
        return self._record.{field}.get_secret_value()
"""


@pytest.mark.parametrize("secret", ["SecretStr", "SecretBytes"])
@pytest.mark.parametrize(
    "owner",
    [
        "from pydantic import BaseModel\nclass Record(BaseModel):\n",
        "from dataclasses import dataclass\n@dataclass\nclass Record:\n",
        "from pydantic_settings import BaseSettings\nclass Record(BaseSettings):\n",
        (
            "from pydantic_settings import BaseSettings\n"
            "class Base(BaseSettings): ...\n"
            "class Record(Base):\n"
        ),
    ],
    ids=["model", "dataclass", "settings", "inherited-settings"],
)
def test_unwrapping_a_secret_field_of_a_record_is_a_value_read(
    tmp_path: Path, owner: str, secret: str
) -> None:
    source = (
        f"import pydantic\n{owner}"
        f"    key: pydantic.{secret}\n"
        f"    spare: pydantic.{secret} | None = None\n"
        + _FIELD_READER.format(field="key")
        + "    def read_spare(self):\n"
        "        return self._record.spare.get_secret_value()\n"
    )

    assert violations(_project(tmp_path, source), OPTIONS) == []


@pytest.mark.parametrize(
    "owner",
    [
        pytest.param(
            "class Record(Settings):\n    key: pydantic.SecretStr\n",
            id="library-base",
        ),
        pytest.param(
            "class Base(Settings):\n    key: pydantic.SecretStr\nclass Record(Base): ...\n",
            id="project-base-annotation",
        ),
        pytest.param(
            "class Record:\n    key: pydantic.SecretStr\n",
            id="no-base",
        ),
    ],
)
def test_a_call_on_a_read_only_value_field_is_a_read_whatever_the_class_inherits(
    tmp_path: Path, owner: str
) -> None:
    source = (
        "import pydantic\nfrom framework.settings import Settings\n"
        + owner
        + _FIELD_READER.format(field="key")
    )

    assert violations(_project(tmp_path, source), OPTIONS) == []


@pytest.mark.parametrize(
    ("record", "field", "unresolved_type"),
    [
        pytest.param(
            "class Vault: ...\nclass Record(BaseSettings):\n    key: Vault\n",
            "key",
            "app.control.Vault",
            id="service-in-settings",
        ),
        pytest.param(
            "class SecretStr: ...\nclass Record(BaseSettings):\n    key: SecretStr\n",
            "key",
            "app.control.SecretStr",
            id="project-class-of-the-same-name",
        ),
        pytest.param(
            "class Record(BaseSettings):\n    key = load()\n",
            "key",
            None,
            id="untyped-field",
        ),
        pytest.param(
            "class Vault: ...\nclass Record(Settings):\n    key: Vault\n",
            "key",
            "app.control.Record",
            id="service-in-library-settings",
        ),
        pytest.param(
            "class Record(Settings):\n    key = load()\n",
            "key",
            "app.control.Record",
            id="untyped-field-of-library-settings",
        ),
        pytest.param(
            "class Record(Settings):\n    key: list[str]\n",
            "key",
            "app.control.Record",
            id="mutable-collection-in-library-settings",
        ),
        pytest.param(
            "class Record(BaseSettings):\n    key: pydantic.SecretStr\n",
            "key.inner",
            None,
            id="attribute-of-a-secret",
        ),
    ],
)
def test_the_name_get_secret_value_alone_exempts_nothing(
    tmp_path: Path, record: str, field: str, unresolved_type: str | None
) -> None:
    source = (
        "import pydantic\nfrom framework.settings import Settings\n"
        "from pydantic_settings import BaseSettings\n"
        + record
        + _FIELD_READER.format(field=field)
    )

    [finding] = violations(_project(tmp_path, source), OPTIONS)

    assert finding.expected is not None
    evidence = finding.expected["namespace_evidence"]
    assert evidence["unresolved_type"] == unresolved_type


_FACTORY_SOURCE = (
    "from dataclasses import dataclass, field\n"
    "from framework import State, needs\n\n"
    "@dataclass\n"
    "class Counts:\n"
    "    seen: set[str] = field(default_factory=set)\n\n"
    "class Service:\n"
    "    def ping(self) -> None: ...\n\n"
    "class Plugin:\n"
    "    _state = State[Counts](Counts)\n"
    "    _service = needs(Service)\n\n"
    "    def run(self, name):\n"
    "        self._state.seen.add(name)\n"
    "        self._service.helper.ping()\n"
)


def test_instance_factories_type_class_attributes_they_make(tmp_path: Path) -> None:
    config = CONFIG + (
        "style:\n  navigation:\n"
        "    instance_factories: [framework.State, framework.needs]\n"
    )
    root = _project(tmp_path, _FACTORY_SOURCE, config)

    found = violations(root, OPTIONS)

    assert [v.expected["stored_path"] for v in found if v.expected] == [
        "self._service.helper"
    ]


def test_undeclared_factories_leave_class_attributes_unresolved(
    tmp_path: Path,
) -> None:
    root = _project(tmp_path, _FACTORY_SOURCE)

    assert [v.line for v in violations(root, OPTIONS)] == [16, 17]


def test_closest_package_override_sets_navigation(tmp_path: Path) -> None:
    config = CONFIG + (
        "style:\n  navigation: {namespace_types: [sdk.Client]}\n"
        "overrides:\n  app: {match: app, style: {navigation: {}}}\n"
    )
    root = _project(tmp_path, _SDK_SOURCE, config)

    assert len(violations(root, OPTIONS)) == 1


_HANDLES = {
    "app/__init__.py": "",
    "app/clip.py": "class ClipClient: ...\nclass Other: ...\n",
    "app/handles.py": """\
        from abc import ABC
        from app.clip import ClipClient

        class Handle[T](ABC):
            def __init__(self, clip: ClipClient) -> None:
                self._clip = clip
        """,
}
_NAVIGATION = "style: {navigation: {namespace_types: [app.clip.ClipClient]}}\n"
_SCENES = """\
from app.clip import ClipClient, Other
from app.handles import Handle
from sdk import External, track

{classes}
    def list(self):
        return self._clip.scenes.list()
"""


@pytest.mark.parametrize(
    "classes",
    [
        "class Scenes(Handle[int]):",
        "class Collection(Handle[int]): ...\nclass Scenes(Collection):",
        "class Named: ...\nclass Scenes(Named, Handle[int]):",
        """\
class Scenes(Handle[int]):
    def __init__(self, clip: ClipClient) -> None:
        super().__init__(clip)
        self.name = "scenes"
""",
    ],
    ids=["direct", "two-levels", "mixin", "super-init"],
)
def test_declared_namespace_types_apply_to_inherited_attributes(
    tmp_path: Path, classes: str
) -> None:
    files = {**_HANDLES, "app/scenes.py": _SCENES.format(classes=classes)}
    root = write_project(tmp_path, {**files, "smelt.yml": CONFIG})

    [found] = violations(root, OPTIONS)
    assert found.expected is not None
    evidence = found.expected["namespace_evidence"]
    assert evidence["root_type"] == "app.clip.ClipClient"

    write_project(root, {"smelt.yml": CONFIG + _NAVIGATION})
    assert violations(root, OPTIONS) == []


@pytest.mark.parametrize(
    "classes",
    [
        """\
class Scenes(Handle[int]):
    def __init__(self, clip: Other) -> None:
        self._clip = clip
""",
        "class Scenes(Handle[int]):\n    _clip: Other\n",
        "class Scenes(Handle[int]):\n    _clip = Other()\n",
        """\
class Scenes(Handle[int]):
    def replace(self, clip: ClipClient) -> None:
        self._clip = clip
""",
        """\
class Scenes(Handle[int]):
    def replace(self, pair) -> None:
        self._clip, self._other = pair
""",
        """\
class Scenes(Handle[int]):
    @track
    def replace(self, clip) -> None:
        self._clip = clip
""",
        """\
class Rebound(Handle[int]):
    def __init__(self, clip: Other) -> None:
        self._clip = clip

class Scenes(Rebound):
""",
        """\
class Mixin:
    def __init__(self, clip: Other) -> None:
        self._clip = clip

class Scenes(Mixin, Handle[int]):
""",
        """\
class Either:
    def __init__(self, clip: ClipClient, other: Other, first: bool) -> None:
        if first:
            self._clip = clip
        else:
            self._clip = other

class Scenes(Either):
""",
        "class Scenes(External, Handle[int]):",
        "class Scenes(External):",
    ],
    ids=[
        "init",
        "class-annotation",
        "class-value",
        "method",
        "tuple-target",
        "decorated-method",
        "intermediate-class",
        "conflicting-bases",
        "conditional",
        "external-mixin",
        "external-only",
    ],
)
def test_rebound_or_unresolved_inherited_attributes_stay_reported(
    tmp_path: Path, classes: str
) -> None:
    files = {**_HANDLES, "app/scenes.py": _SCENES.format(classes=classes)}
    root = write_project(tmp_path, {**files, "smelt.yml": CONFIG + _NAVIGATION})

    assert [
        v.expected["stored_path"] for v in violations(root, OPTIONS) if v.expected
    ] == ["self._clip.scenes"]


def test_navigation_names_must_be_qualified(tmp_path: Path) -> None:
    config = CONFIG + "style: {navigation: {namespace_types: [Client]}}\n"
    root = _project(tmp_path, _SDK_SOURCE, config)

    with pytest.raises(Exception, match="qualified name"):
        check(root, OPTIONS)
