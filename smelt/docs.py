from __future__ import annotations

import json
import re
import tomllib
from itertools import chain
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urljoin

from .diagnostics.fixes import FixAvailability
from .diagnostics.legacy_codes import RENAMED_RULES
from .diagnostics.violation import DOCS_BASE_URL
from .engine.rules.selection import rule_meta
from .engine.schema import config_json_schema
from .rules.base import Integration
from .rules.packs import build_pack
from .rules.registry import build_rule_set, catalog_metadata
from .rules.renames import migration_catalog, removal_catalog

if TYPE_CHECKING:
    from collections.abc import Sequence

    from .rules.base import RuleContract


SCHEMA_FILE = "docs/schema/smelt.schema.json"
DOCS_DIR = "docs/rules"
INTEGRATIONS_DIR = "docs/integrations"
_ROOT = Path(__file__).resolve().parent.parent


def check_generated_files(
    root: Path,
) -> list[str]:
    generated = _generated_files()
    drift = [
        name
        for name, content in generated.items()
        if not (root / name).is_file()
        or (root / name).read_text(encoding="utf-8") != content
    ]
    return sorted([*drift, *_unexpected_generated_files(root, generated)])


def write_generated_files(
    root: Path,
) -> list[str]:
    changed = []
    generated = _generated_files()
    for name, content in generated.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.is_file() or path.read_text(encoding="utf-8") != content:
            path.write_text(content, encoding="utf-8", newline="\n")
            changed.append(name)
    for name in _unexpected_generated_files(root, generated):
        (root / name).unlink()
        changed.append(name)
    return changed


def _unexpected_generated_files(root: Path, generated: dict[str, str]) -> list[str]:
    found = chain(
        (root / DOCS_DIR).rglob("*"),
        (root / INTEGRATIONS_DIR).rglob("*"),
        (root / "smelt/packs").glob("*.json"),
    )
    files = (path.relative_to(root).as_posix() for path in found if path.is_file())
    return sorted(file for file in files if file not in generated)


def _generated_files() -> dict[str, str]:
    rules = build_rule_set().rules
    files = {SCHEMA_FILE: json.dumps(config_json_schema(), indent=2) + "\n"}
    sources = sorted((_ROOT / ".smelt/packs").glob("*.py"))
    if not sources:
        raise ValueError("Missing rule pack sources in .smelt/packs")
    for source in sources:
        name, manifest = build_pack(source)
        if name != source.stem.replace("_", "-"):
            raise ValueError(f"{source} must match its namespace {name}")
        files[f"smelt/packs/{name}.json"] = manifest
    files["smelt/rules/migrations.json"] = (
        json.dumps(migration_catalog(), indent=2) + "\n"
    )
    files["smelt/rules/renames.json"] = json.dumps(RENAMED_RULES, indent=2) + "\n"
    files["smelt/rules/removals.json"] = json.dumps(removal_catalog(), indent=2) + "\n"
    files["smelt/rules/catalog.json"] = json.dumps(catalog_metadata(), indent=2) + "\n"
    core = [rule for rule in rules if rule.integration is None]
    files[f"{DOCS_DIR}/README.md"] = _rule_index(core)
    for rule in core:
        files[f"{DOCS_DIR}/{rule.code}.md"] = _rule_page(rule)
    files.update(_integration_pages(rules))
    files["docs/generated/README.pypi.md"] = _pypi_readme()
    files["smelt/__init__.py"] = f'__version__ = "{_project_version()}"\n'
    return files


def _integration_pages(rules: Sequence[RuleContract]) -> dict[str, str]:
    files = {}
    index = [
        "# Library integrations",
        "",
        "`smelt rules --all` marks library rules with their integration. An import never enables a check.",
        "Add rules individually to `smelt.yml`. See also the [core catalog](../rules/README.md).",
        "",
    ]
    for integration in Integration:
        members = [rule for rule in rules if rule.integration is integration]
        directory = f"{INTEGRATIONS_DIR}/{integration.value}"
        index.append(f"- [{integration.value}]({integration.value}/README.md)")
        lines = [
            f"# {integration.value}",
            "",
            f"Browse these rules with `smelt explain {integration.value}`. "
            "The imports below control discovery in `smelt rules --unconfigured`. "
            "Checks run only when configured or explicitly selected.",
            "",
            "| Rule | Reviewed files | Import (any) |",
            "| --- | --- | --- |",
        ]
        for rule in members:
            filename = rule.code.split("/", 1)[1] + ".md"
            imports = ", ".join(f"`{root}`" for root in sorted(rule.import_roots))
            lines.append(
                f"| [{rule.name}]({filename}) | {rule_meta(rule).scope} | {imports} |"
            )
            files[f"{directory}/{filename}"] = _rule_page(rule)
            files[f"{DOCS_DIR}/{rule.code}.md"] = (
                f"# {rule.name}\n\n[Full rule and examples](../../integrations/{integration.value}/{filename})\n\n"
                f"## How to fix\n\n{rule.explain().fix}\n"
            )
        lines.extend(
            [
                "",
                "## Enable one rule",
                "",
                "```yaml",
                "rules:",
                f"  {members[0].name}: on",
                "```",
                "",
                "[All integrations](../README.md)",
            ]
        )
        files[f"{directory}/README.md"] = "\n".join(lines) + "\n"
    files[f"{INTEGRATIONS_DIR}/README.md"] = "\n".join(index) + "\n"
    return files


def _pypi_readme() -> str:
    content = (_ROOT / "README.md").read_text(encoding="utf-8")
    release = (
        DOCS_BASE_URL.removesuffix("/main/docs/rules") + f"/v{_project_version()}/"
    )

    def target(match: re.Match[str]) -> str:
        original = match.group()
        return original if original.startswith("#") else urljoin(release, original)

    return re.sub(r"(?<=\]\()[^()\s]+(?=\))", target, content)


def _project_version() -> str:
    manifest = (_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    return str(tomllib.loads(manifest)["project"]["version"])


def _rule_page(rule: RuleContract) -> str:
    doc = rule.explain()
    meta = rule_meta(rule)
    lines = [
        f"# {rule.name}",
        "",
        doc.summary,
        "",
        f"- **Category:** {meta.category.value}",
        f"- **Activation:** {meta.activation.mode} — {meta.activation.description}",
        f"- **Automatic fix:** {_FIX_AVAILABILITY[meta.fix]}",
        f"- **Guide:** {doc.canonical}",
        *(
            f"- **{label}:** {text}"
            for label, text in (
                ("Smell", doc.smell),
                ("No smell", doc.no_smell),
                ("Fix", doc.repair),
            )
            if text
        ),
        "",
        "## Why",
        "",
        doc.rationale,
        "",
        "## Bad",
        "",
        f"```{doc.example_language}",
        doc.bad,
        "```",
        "",
        "## Good",
        "",
        f"```{doc.example_language}",
        doc.good,
        "```",
        "",
        "## How to fix",
        "",
        doc.fix,
    ]
    if doc.config:
        lines += ["", "## Config", "", *(f"- `{key}`" for key in doc.config)]
    lines += ["", f"Explain it in the terminal with `smelt explain {rule.code}`."]
    return "\n".join(lines) + "\n"


_FIX_AVAILABILITY = {
    FixAvailability.ALWAYS: "every finding carries a fix",
    FixAvailability.SOMETIMES: "some findings carry a fix",
    FixAvailability.NONE: "none; repair by hand",
}


def _rule_index(rules: list[RuleContract]) -> str:
    lines = [
        "# Core rules",
        "",
        "See [library integrations](../integrations/README.md) and [project rules](../project-rules.md).",
        "",
        "| Rule | Category | Activation |",
        "| --- | --- | --- |",
    ]
    for rule in rules:
        meta = rule_meta(rule)
        lines.append(
            f"| [{rule.name}]({rule.name}.md) | "
            f"{meta.category.value} | {meta.activation.mode} |"
        )
    lines += [
        "",
        "`smelt rules --all` includes all integrations and loaded project rules.",
    ]
    return "\n".join(lines) + "\n"
