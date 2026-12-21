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


def _constructed_outside(name: str, package: str) -> list[str]:
    return [
        f"{path.relative_to(PROJECT_ROOT)}:{node.lineno}"
        for path, tree in _modules()
        if path.relative_to(PACKAGE).parts[0] != package
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == name
    ]


def test_only_evidence_constructs_verified_observations():
    assert _constructed_outside("VerifiedObservation", "evidence") == []


def test_only_observability_builds_snapshots():
    """So a snapshot can only come from verified, reconciled evidence."""
    assert _constructed_outside("NetworkSnapshot", "observability") == []


def test_only_evidence_touches_the_database():
    offenders = [
        str(path.relative_to(PROJECT_ROOT))
        for path, tree in _modules()
        if path.relative_to(PACKAGE).parts[0] != "evidence"
        # The CLI imports sqlite3 only to report its errors; opening or using a connection is what's banned.
        and any(isinstance(n, ast.Attribute) and (n.attr == "_conn" or ast.unparse(n) == "sqlite3.connect")
                for n in ast.walk(tree))
    ]
    assert offenders == [], f"evidence tables reachable outside evidence/: {offenders}"


def _imported_modules(path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}


def test_snapshot_collection_cannot_reach_a_model():
    for path in (PACKAGE / "orchestration" / "snapshot.py", PACKAGE / "observability" / "state.py"):
        hits = {m for m in _imported_modules(path) if "planner" in m or ".models" in m}
        assert hits == set(), f"{path.name} imports {hits}"


def test_observability_never_reaches_a_device():
    for path in (PACKAGE / "observability").glob("*.py"):
        hits = {m for m in _imported_modules(path) if ".collector" in m or ".orchestration" in m}
        assert hits == set(), f"{path.name} imports {hits}"
