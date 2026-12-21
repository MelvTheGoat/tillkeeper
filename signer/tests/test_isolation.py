"""The signer holds the wallet key, so it must stay small and stand alone."""

import ast
from pathlib import Path

import tillkeeper_signer

SOURCE = Path(tillkeeper_signer.__file__).parent


def imported_packages(code: str) -> set[str]:
    """Return the top-level name of every package that the code imports."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(code)):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module.split(".")[0])
    return names


def test_import_finder_sees_both_import_styles() -> None:
    code = "import tillkeeper.api\nfrom json import loads\nfrom . import keys"
    assert imported_packages(code) == {"tillkeeper", "json"}


def test_signer_never_imports_the_main_package() -> None:
    files = list(SOURCE.rglob("*.py"))
    assert files
    for file in files:
        assert "tillkeeper" not in imported_packages(file.read_text()), file
