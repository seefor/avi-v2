"""Architecture rules enforced as tests, so they aren't only documentation."""

import ast

from avi_core.config import PROJECT_ROOT

PACKAGE = PROJECT_ROOT / "avi_core"
DEVICE_LIBRARIES = {"pyats", "unicon", "nornir", "netmiko", "scrapli", "napalm"}


def _modules():
    for path in PACKAGE.rglob("*.py"):
        yield path, ast.parse(path.read_text(encoding="utf-8"))


def _imported_roots(tree: ast.AST) -> set[str]:
    roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            roots.add(node.module.split(".")[0])
    return roots


def test_only_security_constructs_authorized_tool_call():
    offenders = []
    for path, tree in _modules():
        if path.relative_to(PACKAGE).parts[0] == "security":
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "AuthorizedToolCall":
                offenders.append(f"{path.relative_to(PROJECT_ROOT)}:{node.lineno}")
    assert offenders == [], f"AuthorizedToolCall constructed outside security/: {offenders}"


def test_only_collector_imports_device_libraries():
    offenders = []
    for path, tree in _modules():
        if path.relative_to(PACKAGE).parts[0] == "collector":
            continue
        hits = _imported_roots(tree) & DEVICE_LIBRARIES
        if hits:
            offenders.append(f"{path.relative_to(PROJECT_ROOT)}: {sorted(hits)}")
    assert offenders == [], f"device libraries imported outside collector/: {offenders}"


def test_no_executor_exists_before_episode_09():
    assert not (PACKAGE / "executor").exists(), "Executor arrives in Episode 09"
