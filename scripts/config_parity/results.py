import json
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from smelt.config.documents import JsonObject
from smelt.config.errors import ConfigError
from smelt.config.loaded import LoadedConfig
from smelt.config.loader import load_config
from smelt.config.models import MemberStructureConfig, RuleOverride, StructureConfig


def native_result(path: Path, native: Path) -> JsonObject:
    result = subprocess.run(
        [str(native), "--internal-config", str(path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if result.returncode != 0:
        return {"ok": False, "error": f"rust failed: {result.stderr}"}
    described: JsonObject = json.loads(result.stdout)
    return described


def python_result(path: Path) -> JsonObject:
    try:
        loaded = load_config(path)
    except ConfigError as error:
        return {"ok": False, "error": str(error)}
    except Exception as error:  # noqa: BLE001 -- A crash is a compared result.
        return {"ok": False, "crash": repr(error)}
    described: JsonObject = json.loads(_describe(loaded))
    return described


def _setting(value: Any) -> Any:
    return _dump_model(value) if isinstance(value, RuleOverride) else value


def _describe(loaded: LoadedConfig) -> str:
    config = loaded.config
    base = config.workspace_base
    description = {
        "ok": True,
        "config": _dump_model(config),
        "structure": _dump_model(config.structure),
        "contracts": _contracts(config.structure),
        "members": {
            path: {
                "structure": _dump_model(member.structure),
                "contracts": _contracts(member.structure),
                "packages": list(member.packages),
            }
            for path, member in config.members.items()
        },
        "workspace_base": None
        if base is None
        else {
            "config": _dump_model(base),
            "structure": _dump_model(base.structure),
        },
        "workspace_packages": {
            path: list(names) for path, names in config.workspace_packages.items()
        },
        "rule_layers": [_rules(layer) for layer in config.rule_layers],
        "strict_coverage": config.strict_coverage,
        "diagnostics": [
            {"path": issue.path, "message": issue.message, "source": issue.source}
            for issue in loaded.diagnostics
        ],
        "path": loaded.path.as_posix(),
        "inputs": [path.as_posix() for path in loaded.inputs],
        "origins": dict(loaded.origins),
        "member": loaded.member,
        "rule_sources": list(loaded.rule_sources),
    }
    return json.dumps(description)


def _dump_model(model: Any) -> Any:
    return model.model_dump(mode="json", by_alias=True)


def _contracts(structure: StructureConfig | MemberStructureConfig) -> JsonObject:
    return {
        name: {
            "style_location": contract.style_location,
            "style_override": contract.style_override,
        }
        for name, contract in structure.contracts.items()
    }


def _rules(settings: Mapping[str, Any]) -> JsonObject:
    return {key: _setting(value) for key, value in settings.items()}
