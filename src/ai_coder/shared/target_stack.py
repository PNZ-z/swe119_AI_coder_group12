# Peining Zhang, peiniz1@uci.edu
"""Dependency stack that every generated project is built, tested, and delivered with.

The pinned list lives in target-requirements.txt (plain text, so the Dockerfile can
install it too). This module parses it once and offers the checks the generation and
testing services apply to model output.
"""

import ast
import re
import sys
from pathlib import Path

_PIN = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==([A-Za-z0-9.+!-]+)$")


def parse(path: Path) -> dict[str, str]:
    """Read `name==version` lines, ignoring blank lines and `#` comments."""
    dependencies = {}
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        match = _PIN.match(line)
        if not match:
            raise ValueError(f"{path.name} line {number} is not an exact `name==version` pin")
        dependencies[match.group(1).lower()] = match.group(2)
    return dependencies


DEPENDENCIES = parse(Path(__file__).with_name("target-requirements.txt"))

# Top-level import names the pinned packages provide. All six import as their own name.
IMPORT_NAMES = {"fastapi", "starlette", "pydantic", "uvicorn", "httpx", "pytest"}

# These FastAPI helpers need python-multipart, which is not in the pinned list.
BANNED_FASTAPI_NAMES = {"Form", "File", "UploadFile"}

_ALLOWED = IMPORT_NAMES | set(sys.stdlib_module_names)


def requirements_txt() -> str:
    """Return the delivered requirements.txt (pins only, no repository comments)."""
    return "".join(f"{name}=={version}\n" for name, version in DEPENDENCIES.items())


def allowed_packages_text() -> str:
    """Describe the allowed third-party packages for model prompts."""
    return ", ".join(f"{name} {version}" for name, version in DEPENDENCIES.items())


def _imported_modules(tree: ast.AST) -> set[str]:
    """Top-level names of absolute imports in one parsed module."""
    modules = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            modules.add(node.module.split(".")[0])
    return modules


def foreign_imports(source: str, local_modules: set[str] = frozenset()) -> set[str]:
    """Return imports outside the pinned list, the standard library, and the project's own modules.

    Raises SyntaxError when the source is not valid Python.
    """
    return _imported_modules(ast.parse(source)) - _ALLOWED - set(local_modules)


def banned_fastapi_names(source: str) -> set[str]:
    """Return FastAPI helpers used by the source that need packages outside the list.

    Raises SyntaxError when the source is not valid Python.
    """
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "fastapi":
            found.update(alias.name for alias in node.names if alias.name in BANNED_FASTAPI_NAMES)
        elif (
            isinstance(node, ast.Attribute) and node.attr in BANNED_FASTAPI_NAMES
            and isinstance(node.value, ast.Name) and node.value.id == "fastapi"
        ):
            found.add(node.attr)
    return found


def local_module_names(paths) -> set[str]:
    """Top-level module names a project's own Python files and packages can be imported as."""
    names = set()
    for path in paths:
        first = path.split("/")[0]
        if first.endswith(".py"):
            names.add(first[:-3])
        elif "/" in path and path.endswith(".py"):
            names.add(first)
    return names


def check_imports(files: dict[str, str], local_modules: set[str]) -> None:
    """Reject Python files that import packages outside the pinned stack.

    Raises ValueError naming the file and the offending package or helper.
    """
    for path, content in files.items():
        if not path.endswith(".py"):
            continue
        try:
            foreign = foreign_imports(content, local_modules)
            banned = banned_fastapi_names(content)
        except SyntaxError as exc:
            raise ValueError(f"{path} has a syntax error on line {exc.lineno}: {exc.msg}") from exc
        if foreign:
            raise ValueError(
                f"{path} imports {', '.join(sorted(foreign))}, which is not installed; "
                f"only the standard library and {', '.join(sorted(IMPORT_NAMES))} are available"
            )
        if banned:
            raise ValueError(
                f"{path} uses fastapi {', '.join(sorted(banned))}, which needs python-multipart; "
                "accept a JSON body with a Pydantic model instead"
            )
