import os
import sysconfig
from pathlib import Path

from scripts.benchmarks.installs import git
from scripts.benchmarks.sources import shared_sources

SMELT = Path(sysconfig.get_path("scripts")) / (
    "smelt.exe" if os.name == "nt" else "smelt"
)


def _revision(root: Path, *, layer: str, rule: str, modules: int) -> Path:
    package = root / "shop" / layer
    package.mkdir(parents=True)
    (root / "smelt.yml").write_text(
        "version: 4\n"
        "project: {root_packages: [shop]}\n"
        f"architecture: {{layer_root: shop, layers: {{{layer}: {{may_depend_on: []}}}}}}\n"
        f"rules: {{{rule}: error}}\n",
        encoding="utf-8",
    )
    (root / "shop" / "__init__.py").touch()
    (package / "__init__.py").touch()
    for number in range(modules):
        (package / f"module_{number}.py").write_text("VALUE = 1\n", encoding="utf-8")
    git(root, "init", "--quiet")
    git(root, "add", "--all")
    git(root, "commit", "--quiet", "-m", "revision")
    return root


def test_every_revision_checks_the_candidates_source_under_its_own_policy(
    tmp_path: Path,
) -> None:
    release = _revision(
        tmp_path / "release",
        layer="orders",
        rule="architecture/import-cycle",
        modules=1,
    )
    candidate = _revision(
        tmp_path / "candidate",
        layer="orders",
        rule="layout/definition-order",
        modules=3,
    )
    roots = {"release": release, "candidate": candidate}

    sources = shared_sources(roots, dict.fromkeys(roots, SMELT), parent=tmp_path)

    assert {
        name: len(list(source.glob("shop/orders/module_*.py")))
        for name, source in sources.items()
    } == {"release": 3, "candidate": 3}
    assert {
        name: (source / "smelt.yml").read_bytes() for name, source in sources.items()
    } == {name: (root / "smelt.yml").read_bytes() for name, root in roots.items()}


def test_revision_keeps_its_checkout_when_its_policy_rejects_the_shared_source(
    tmp_path: Path,
) -> None:
    release = _revision(
        tmp_path / "release",
        layer="orders",
        rule="architecture/import-cycle",
        modules=1,
    )
    candidate = _revision(
        tmp_path / "candidate",
        layer="sales",
        rule="architecture/import-cycle",
        modules=1,
    )
    roots = {"release": release, "candidate": candidate}

    sources = shared_sources(roots, dict.fromkeys(roots, SMELT), parent=tmp_path)

    assert sources == {
        "release": release,
        "candidate": tmp_path / "sources" / "candidate",
    }
