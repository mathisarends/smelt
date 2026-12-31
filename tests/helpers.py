from __future__ import annotations

import json
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import TYPE_CHECKING, Any

from smelt.config import load_config
from smelt.diagnostics.comparison import fingerprints, new_findings
from smelt.engine.check import CheckOptions, CheckOutcome
from smelt.engine.check_run import run_check
from smelt.engine.guide import write_guide
from smelt.engine.policy_document import load_policy
from smelt.engine.snippets import snippet_reader
from smelt.rules.packs import build_pack

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from smelt.diagnostics.report import Report
    from smelt.diagnostics.violation import Violation

FIXTURES = Path(__file__).parent / "fixtures"
RULES_SINCE_V3 = frozenset(
    {
        "complexity/excess-boolean-nesting",
        "complexity/excess-boolean-terms",
        "complexity/excess-branch-statements",
        "complexity/forbidden-generator-unpacking",
        "complexity/inline-aggregate-argument",
        "complexity/inline-await-argument",
        "complexity/inline-comprehension-argument",
        "complexity/inline-conditional-argument",
        "complexity/repeated-numeric-factor",
        "complexity/unused-definition",
        "docs/excess-document-words",
        "docs/forbidden-document",
        "docs/missing-document-budget",
        "docs/excess-instruction-words",
        "idioms/forbidden-broad-suppress",
        "idioms/inline-dict-lookup",
        "idioms/prefer-explicit-else",
        "layout/duplicate-module-prefix",
        "layout/excess-module-name-parts",
        "layout/forbidden-comment",
        "layout/forbidden-directory",
        "layout/forbidden-docstring",
        "layout/forbidden-nested-class",
        "layout/misplaced-local-helper",
        "layout/module-logger-name-convention",
        "meta/empty-project-rule-scope",
        "meta/empty-project-rule-target",
        "meta/prefer-inline-suppression",
        "meta/redundant-exclusion",
        "meta/unknown-project-rule-package",
        "meta/unused-project-rule-exclusion",
        "modeling/excess-literal-key-lookups",
        "modeling/parallel-mapping-fields",
        "modeling/prefer-str-enum-alias",
        "modeling/prefer-str-enum-dispatch",
        "pydantic/mutable-field-in-frozen-model",
        "pydantic/prefer-copy-replace",
        "pydantic/prefer-settings",
        "typing/duplicate-annotated-type",
        "modeling/duplicate-str-enum",
        "modeling/discriminator-name-convention",
        "modeling/misplaced-discriminator",
        "modeling/mutually-exclusive-boolean-parameters",
        "pydantic/type-adapter-naming-convention",
        "tests/bundled-exception-cases",
        "tests/echoed-expectation",
        "tests/elapsed-time-assertion",
        "tests/forbidden-test-import",
        "tests/missing-case-id",
        "tests/opaque-assertion",
        "tests/real-time-wait",
        "tests/redundant-parametrization",
        "tests/stubbed-subject",
        "typing/prefer-named-mapping-key",
        "typing/prefer-narrow-string-parameter",
        "typing/prefer-self-return",
        "typing/prefer-type-statement",
        "typing/redundant-optional-collection",
        "typing/untyped-dict-field",
        "typing/untyped-dict-return",
    }
)
RULES_REMOVED_SINCE_V3 = frozenset(
    {
        "complexity/inline-call-argument",
        "docs/excess-paragraph-words",
        "idioms/missing-broad-except-reason",
        "idioms/prefer-callable-instance",
        "layout/missing-interface-docstring",
        "pydantic/forbidden-settings-default",
        "tests/missing-mirror-test",
    }
)


def write_project(root: Path, files: dict[str, str]) -> Path:
    for relative, content in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(content).lstrip("\n"), encoding="utf-8")
    return root


def add_sample_pack(root: Path) -> None:
    write_project(
        root,
        {
            ".smelt/pack.py": """
                from smelt.rules import Handlers, Keyword, RulePack, decorator_keywords, separate_declarations
                pack = RulePack(
                    "sample",
                    handlers=Handlers(constructors=("sample.Router", "sample.App"), methods=("get", "post", "put")),
                    annotation_wrappers=("sample.Inject",),
                )
                pack.require(
                    "missing-label",
                    decorator_keywords(
                        constructors=("sample.Router",), methods=("get",), enabled_by="public",
                        required=(Keyword(name="label", hint="with a descriptive label"),),
                    ),
                    imports=("sample",),
                    hint="Add a label.",
                )
                pack.require(
                    "local-declaration",
                    separate_declarations(
                        constructors=("sample.Router",), description="sample router",
                        bases=("sample.Record",), class_kind="record", class_file="records.py",
                        factories=("sample.Fault",), value_kind="fault", value_file="faults.py",
                    ),
                    imports=("sample",),
                    hint="Move declarations to their own modules.",
                )
            """,
        },
    )
    pack = build_pack(root / ".smelt/pack.py")
    write_project(root, {".smelt/sample.json": pack.text})
    with (root / "smelt.yml").open("a", encoding="utf-8") as file:
        file.write("\nextensions: [.smelt/sample.json]\n")


def add_packs(root: Path, *names: str) -> Path:
    config = root / "smelt.yml"
    paths = []
    for name in names:
        source = FIXTURES.parents[1] / "smelt" / "packs" / f"{name}.json"
        path = root / ".smelt" / "extensions" / source.name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(source.read_bytes())
        paths.append(f"package:smelt-cli/{name}")
    with config.open("a", encoding="utf-8") as file:
        file.write(f"\nextensions: [{', '.join(paths)}]\n")
    return root


def pack_project(root: Path, files: dict[str, str], *, packs: tuple[str, ...]) -> Path:
    return add_packs(write_project(root, files), *packs)


def add_rules(root: Path, rules: dict[str, str]) -> None:
    path = root / "smelt.yml"
    yaml, policy = load_policy(path.read_text(encoding="utf-8"))
    policy.setdefault("rules", {}).update(rules)
    with path.open("w", encoding="utf-8") as stream:
        yaml.dump(policy, stream)


def check(root: Path, options: CheckOptions | None = None) -> CheckOutcome:
    loaded = load_config(root / "smelt.yml")
    return run_check(loaded, options or CheckOptions())


def coverage_of(report: Report) -> dict[str, Any]:
    assert report.coverage is not None
    return report.coverage.to_json()


def violations(root: Path, options: CheckOptions | None = None) -> list[Violation]:
    return list(check(root, options).report.violations)


def codes_at(found: Sequence[Violation]) -> list[tuple[str, str | None, int | None]]:
    return [(v.code, v.path, v.line) for v in found]


LAYERED_POLICY = """
version: 5
project:
  root_packages: [app]
architecture:
  layers:
    domain: []
    application: [domain]
    infrastructure: [domain, application]
  root_paths:
    domain: domain
    application: application
    infrastructure: infra
"""
LAYERED_CONFIG = LAYERED_POLICY.replace(
    "version: 5\n",
    "version: 5\nrules: {architecture/forbidden-layer-dependency: on}\n",
    1,
)

MEMBER_ARCHITECTURES = {
    "pyproject.toml": '[tool.uv.workspace]\nmembers = ["services/*", "packages/*"]\n',
    "smelt.yml": "version: 5\nproject: {workspace: uv, source_roots: [src]}\nrules: {architecture/uncovered-source: on}\n",
    "services/api/smelt.yml": """
        architecture:
          features: {root: api.features}
          layers:
            domain: []
            application: [domain]
          feature_paths:
            domain: domain
            application: application
        """,
    "services/api/src/api/__init__.py": "",
    "services/api/src/api/features/__init__.py": "",
    "services/api/src/api/features/orders/__init__.py": "",
    "services/api/src/api/features/orders/domain/__init__.py": "",
    "services/api/src/api/features/orders/domain/order.py": "from api.features.users.domain import model\n",
    "services/api/src/api/features/users/__init__.py": "",
    "services/api/src/api/features/users/application/__init__.py": "x = 1\n",
    "services/api/src/api/features/users/application/service.py": "from core.domain import thing\n",
    "services/api/src/api/features/users/domain/__init__.py": "",
    "services/api/src/api/features/users/domain/model.py": "from api.features.users.application import x\n",
    "packages/core/smelt.yml": """
        architecture:
          layers:
            domain: []
            infra: [domain]
          root_paths:
            domain: domain
            infra: infra
          third_party:
            domain: []
        """,
    "packages/core/src/core/__init__.py": "",
    "packages/core/src/core/domain/__init__.py": "",
    "packages/core/src/core/domain/thing.py": "import requests\nfrom core.infra import db\n",
    "packages/core/src/core/infra/__init__.py": "",
    "packages/core/src/core/infra/db.py": "db = 1\n",
}

MEMBER_BOUNDARIES = {
    "pyproject.toml": '[tool.uv.workspace]\nmembers = ["services/*", "packages/*"]\n',
    "smelt.yml": """
        version: 5
        project: {workspace: uv, source_roots: [src]}
        architecture:
          members:
            services/*: {may_depend_on: [packages/*]}
            packages/*: {may_depend_on: []}
        """,
    "services/api/pyproject.toml": '[project]\nname = "web-api"\ndependencies = ["core-lib"]\n[tool.uv.sources]\ncore-lib = {workspace = true}\n',
    "services/api/src/api/__init__.py": "",
    "services/api/src/api/http.py": "from core.model import Order\n",
    "packages/core/pyproject.toml": '[project]\nname = "core-lib"\ndependencies = []\n',
    "packages/core/src/core/__init__.py": "",
    "packages/core/src/core/model.py": "class Order: pass\n",
}


def guide(root: Path, target: str) -> dict[str, Any]:
    loaded = load_config(root / "smelt.yml")
    text = write_guide(loaded, root, [target], full=True, as_json=True)
    document: dict[str, Any] = json.loads(text)
    return document


def instructions(root: Path, target: str) -> dict[str, str]:
    return {rule["rule"]: rule["instruction"] for rule in guide(root, target)["rules"]}


def assert_imports_sorted(directory: Path) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--select", "I001", "."],
        cwd=directory,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def comparison_keys(
    findings: Sequence[Violation], snippet: Callable[[Violation], str]
) -> tuple[str, ...]:
    return tuple(key for item in findings for key in fingerprints(item, snippet(item)))


def introduced(baseline: tuple[str, ...], current: CheckOutcome) -> list[Violation]:
    return new_findings(
        baseline, current.report.violations, snippet_reader(current.context)
    )
