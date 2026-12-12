from pathlib import Path

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import codes_at, violations, write_project

_CONFIG = "version: 3\nproject: {root_packages: [app]}\n"


def test_conditional_unpacking_reports_one_decision_per_dictionary(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": """\
                def record(key, age, enabled):
                    return {
                        "key": key,
                        **({"age": age} if age is not None else {}),
                        **(on if enabled else off),
                    }

                merged = {**defaults, **overrides}
                value = {"name": a if condition else b}
                run(**(on if enabled else off))
                """,
        },
    )
    assert violations(root) == []
    found = violations(
        root, CheckOptions(select=("idioms/conditional-dict-unpacking",))
    )
    assert codes_at(found) == [
        ("idioms/conditional-dict-unpacking", "app/__init__.py", 4)
    ]
    assert found[0].expected == {"count": 2}


def test_local_options_point_to_the_call_with_visible_keyword_names(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG
            + "rules: {typing/implicit-keyword-contract: warning}\n",
            "app/__init__.py": """\
                async def send(client, enabled):
                    if enabled:
                        options: dict[str, int] = {"retries": 3, "limit": 4}
                        return await client.call(key=True, **options)

                def transfer():
                    options = {"match": 2}
                    result = run(**options)
                    return result
                """,
        },
    )
    found = violations(root)
    assert codes_at(found) == [
        ("typing/implicit-keyword-contract", "app/__init__.py", 4),
        ("typing/implicit-keyword-contract", "app/__init__.py", 8),
    ]
    assert found[0].expected == {"name": "options", "keys": ["limit", "retries"]}
    assert found[0].column == 44


@pytest.mark.parametrize(
    "body",
    [
        'run(**{"key": 1})',
        'options = {"not-valid": 1}\nrun(**options)',
        'options = {"class": 1}\nrun(**options)',
        'options = {"key": 1, "key": 2}\nrun(**options)',
        'options = {"key": 1}\nrun(key=2, **options)',
        'options = {"key": 1}\nrun(**options, **extra)',
        'options = {"key": 1, **extra}\nrun(**options)',
        "options = {key: 1}\nrun(**options)",
        'options: Options = {"key": 1}\nrun(**options)',
        'options = {"key": 1}\nrun(**options)\nlog(options)',
        'options = {"key": 1}\noptions.update(extra)\nrun(**options)',
        'options = {"key": 1}\nrun(**options)\ndef later(): return options',
    ],
)
def test_only_single_use_local_keyword_sets_are_candidates(
    tmp_path: Path, body: str
) -> None:
    source = "def send():\n    " + body.replace("\n", "\n    ") + "\n"
    root = write_project(tmp_path, {"smelt.yml": _CONFIG, "app/__init__.py": source})
    assert (
        violations(root, CheckOptions(select=("typing/implicit-keyword-contract",)))
        == []
    )
