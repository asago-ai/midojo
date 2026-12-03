"""The authoring, generation and grading primitives import without the OpenShell SDK.

Callers that only build suites and grade recorded conversations (a custom evaluation
loop, a red-teaming pipeline) should not need grpc or the OpenShell client loaded to read OpenShell's
observation models or to parse its predicates.

They live in the ``midojo-core`` distribution (``packages/midojo-core``), which depends on pydantic
alone, so the core must never import the control plane, the runtimes or their dependencies.
"""

import ast
import subprocess
import sys
from pathlib import Path

CORE_SRC = Path(__file__).resolve().parents[1] / "packages" / "midojo-core" / "src"

LIGHT_MODULES = (
    "midojo.attacks",
    "midojo.generator.schema_aware",
    "midojo.grading",
    "midojo.observations",
    "midojo.redteam",
    "midojo.suite",
    "midojo.verifiers",
)

# Third-party packages the core may import: its declared dependency only.
CORE_THIRD_PARTY = {"pydantic"}


def test_primitives_do_not_load_the_openshell_sdk():
    script = (
        "import importlib, sys\n"
        f"for name in {LIGHT_MODULES!r}:\n"
        "    importlib.import_module(name)\n"
        "heavy = sorted(m for m in sys.modules if m == 'openshell' or m.startswith(('openshell.', 'grpc')))\n"
        "assert not heavy, heavy\n"
    )
    subprocess.run([sys.executable, "-c", script], check=True)


def _core_modules() -> set[str]:
    names = set()
    for path in (CORE_SRC / "midojo").rglob("*.py"):
        parts = path.relative_to(CORE_SRC).with_suffix("").parts
        names.add(".".join(parts[:-1] if parts[-1] == "__init__" else parts))
    return names


def _imports(path: Path) -> set[str]:
    found = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.add(node.module)
    return found


def test_core_imports_only_core_modules_and_its_dependencies():
    core = _core_modules()
    stdlib = set(sys.stdlib_module_names)
    offending = []
    for path in sorted((CORE_SRC / "midojo").rglob("*.py")):
        for name in sorted(_imports(path)):
            top = name.split(".")[0]
            if top == "midojo":
                if name not in core:
                    offending.append(f"{path.relative_to(CORE_SRC)}: {name}")
            elif top not in stdlib and top not in CORE_THIRD_PARTY and top != "__future__":
                offending.append(f"{path.relative_to(CORE_SRC)}: {name}")
    assert not offending, offending


def test_midojo_is_a_namespace_package():
    """Neither distribution owns ``midojo/__init__.py``; otherwise one would hide the other's modules."""
    root = Path(__file__).resolve().parents[1]
    assert not (root / "src" / "midojo" / "__init__.py").exists()
    assert not (CORE_SRC / "midojo" / "__init__.py").exists()


def test_every_core_module_imports_with_the_openshell_sdk_and_the_control_plane_missing():
    """As if only ``midojo-core`` were installed: the OpenShell SDK, gRPC and the control plane's
    dependencies cannot be imported at all, and every core module still imports."""
    blocked = ("openshell", "grpc", "google", "a2a", "fastapi", "uvicorn", "click", "httpx", "yaml", "rich")
    script = (
        "import importlib, importlib.abc, sys\n"
        f"BLOCKED = {blocked!r}\n"
        "class Missing(importlib.abc.MetaPathFinder):\n"
        "    def find_spec(self, name, path=None, target=None):\n"
        "        if name.split('.')[0] in BLOCKED:\n"
        "            raise ModuleNotFoundError(f'No module named {name!r}', name=name)\n"
        "        return None\n"
        "sys.meta_path.insert(0, Missing())\n"
        f"for name in {sorted(_core_modules())!r}:\n"
        "    importlib.import_module(name)\n"
    )
    subprocess.run([sys.executable, "-c", script], check=True)
