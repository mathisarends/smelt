from __future__ import annotations

from textwrap import dedent
from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

CONFIG = "version: 3\nproject: {root_packages: [app]}\n"
OPTIONS = CheckOptions(
    select=(
        "fastapi-canon/contract-in-router",
        "fastapi-canon/contract-in-router",
    )
)
ROUTER_PATH = "app/presentation/router/files.py"


def _project(tmp_path: Path, source: str, *, config: str = CONFIG) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": config,
            "app/__init__.py": "",
            "app/platform/__init__.py": "from .schemas import CamelCaseModel as WireModel\n",
            "app/platform/schemas.py": dedent("""\
                from pydantic import BaseModel

                class CamelCaseModel(BaseModel):
                    pass
                """),
            "app/presentation/__init__.py": "",
            "app/presentation/router/__init__.py": "",
            "app/presentation/schemas.py": dedent("""\
                from pydantic import BaseModel

                class FileResponse(BaseModel):
                    path: str
                """),
            "app/presentation/errors.py": (
                "from fastapi_canon import Error\n"
                'FILE_MISSING = Error(FileNotFoundError, status=404, code="file_missing")\n'
            ),
            ROUTER_PATH: source,
        },
    )


@pytest.mark.parametrize("constructor", ["Router", "APIRouter"])
def test_reports_definitions_in_split_canon_router(
    tmp_path: Path, constructor: str
) -> None:
    root = _project(
        tmp_path,
        dedent("""\
            import fastapi_canon as canon
            from fastapi_canon.error import Error as Problem
            from pydantic import BaseModel as Model
            from ...platform import WireModel

            router: canon.APIRouter = canon.APIRouter()

            class CreateFileRequest(Model):
                name: str

            class FileInfo(WireModel):
                path: str

            class NewFileInfo(FileInfo):
                size: int

            FILE_ERROR: Problem = Problem(FileNotFoundError, status=404, code="file_missing")
            """).replace("canon.APIRouter", f"canon.{constructor}"),
    )
    assert [
        (finding.code, finding.path, finding.line, finding.expected)
        for finding in violations(root, OPTIONS)
    ] == [
        (
            "fastapi-canon/contract-in-router",
            ROUTER_PATH,
            8,
            {"name": "CreateFileRequest", "module": "schemas.py"},
        ),
        (
            "fastapi-canon/contract-in-router",
            ROUTER_PATH,
            11,
            {"name": "FileInfo", "module": "schemas.py"},
        ),
        (
            "fastapi-canon/contract-in-router",
            ROUTER_PATH,
            14,
            {"name": "NewFileInfo", "module": "schemas.py"},
        ),
        (
            "fastapi-canon/contract-in-router",
            ROUTER_PATH,
            17,
            {"name": "FILE_ERROR", "module": "errors.py"},
        ),
    ]


def test_shared_contracts_and_handler_exceptions_stay_in_scope(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        dedent("""\
            from fastapi import HTTPException
            from fastapi_canon import APIRouter as Router

            from ..errors import FILE_MISSING
            from ..schemas import FileResponse

            router = Router(raises=[FILE_MISSING])

            @router.get("/files", response_model=FileResponse)
            def get_file():
                raise HTTPException(status_code=404)
            """),
    )
    assert violations(root, OPTIONS) == []


@pytest.mark.parametrize(
    "router_source",
    [
        "from fastapi import APIRouter\nrouter = APIRouter()\n",
        "from fastapi_canon import APIRouter\nrouter = configured_router()\n",
        "from fastapi_canon import APIRouter\nAPIRouter = CustomRouter\nrouter = APIRouter()\n",
        "from fastapi_canon import APIRouter\ndef build():\n    return APIRouter()\n",
    ],
)
def test_requires_a_statically_recognized_canon_router(
    tmp_path: Path, router_source: str
) -> None:
    root = _project(
        tmp_path,
        router_source
        + dedent("""\
            from fastapi_canon import Error
            from pydantic import BaseModel

            class FileResponse(BaseModel):
                path: str

            FILE_MISSING = Error(FileNotFoundError, status=404, code="file_missing")
            """),
    )
    assert violations(root, OPTIONS) == []


def test_shadowed_model_and_error_imports_are_unresolved(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        dedent("""\
            from fastapi_canon import APIRouter, Error
            from pydantic import BaseModel

            router = APIRouter()
            BaseModel = LocalModel
            Error = LocalError

            class FileResponse(BaseModel):
                path: str

            FILE_MISSING = Error()
            """),
    )
    assert violations(root, OPTIONS) == []


def test_one_rule_covers_models_and_errors_together(tmp_path: Path) -> None:
    source = dedent("""\
        from fastapi_canon import APIRouter, Error
        from pydantic import BaseModel

        router = APIRouter()

        class FileResponse(BaseModel):
            path: str

        FILE_MISSING = Error(FileNotFoundError, status=404, code="file_missing")
        """)
    assert violations(_project(tmp_path, source)) == []
    config = CONFIG + "rules: {fastapi-canon/contract-in-router: warning}\n"
    root = _project(tmp_path, source, config=config)
    assert [(v.code, v.line) for v in violations(root)] == [
        ("fastapi-canon/contract-in-router", 6),
        ("fastapi-canon/contract-in-router", 9),
    ]
