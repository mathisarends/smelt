from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc


class FileNameConvention(Rule):
    name = "layout/file-name-convention"
    code = name
    category = Category.LAYOUT
    scope = "project"
    activation = POLICIES["layout/file-name-convention"]
    requires = frozenset({Index.FILES})
    doc = RuleDoc(
        summary="A YAML or Compose filename differs from the project's canonical spelling.",
        rationale=(
            "Choose spellings once in rules.layout/file-name-convention to keep configuration "
            "filenames consistent. yaml_extension (yaml or yml) checks lowercase "
            ".yaml and .yml filenames below the directory containing smelt.yml, "
            "including the Smelt configuration itself, Compose files and hidden "
            "directories such as .github. compose_basename (compose or "
            "docker-compose) recognizes compose.yaml, docker-compose.yml and dotted "
            "variants such as docker-compose.override.yaml anywhere below the "
            "project root; variant suffixes are preserved. A file violating both "
            "options gets one finding with the fully corrected path. "
            ".pre-commit-config.yaml, .pre-commit-hooks.yaml and pnpm-lock.yaml "
            "are never reported, because pre-commit and pnpm require these exact "
            "names. Skill metadata keeps the required path skills/*/agents/openai.yaml. Custom "
            "filenames such as stack.yaml are not classified by content. Project "
            "exclusions and tool/cache directories are skipped. No YAML contents "
            "are parsed, and an omitted option permits either spelling even with "
            "--select ALL."
        ),
        bad="# With yaml_extension: yaml, compose_basename: compose\n# settings.yml\n# docker-compose.override.yaml",
        good="# With yaml_extension: yaml, compose_basename: compose\n# settings.yaml\n# compose.override.yaml",
        fix="Rename the file to the expected path and update references to its old name, including CI, scripts, docker compose -f arguments and extends entries. Check for existing destination files before renaming. No file or reference is changed automatically. Use a reasoned project.exclude or ignore.paths entry for other filenames that an external tool or service requires.",
        canonical="Use the project's canonical YAML and Compose file names",
        config=(
            "rules.layout/file-name-convention.yaml_extension",
            "rules.layout/file-name-convention.compose_basename",
            "project.exclude",
            "ignore",
        ),
        example_language="yaml",
    )
