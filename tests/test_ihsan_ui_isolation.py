"""The UI isolation boundary — kernels never import the ui layer.

The ui/ package holds everything that renders or serves: surfaces, static
assets, the server, the design system. It may import the kernels; nothing
kernel-side may import it back. This test walks the kernel modules and fails
on any ui import — the boundary is structural, not a convention.
"""
import ast
from pathlib import Path

IHSAN = Path(__file__).parent.parent / "core" / "freeda_core" / "ihsan_personas"


def kernel_modules():
    for path in sorted(IHSAN.glob("*.py")):
        yield path


def test_no_kernel_module_imports_the_ui_layer():
    offenders = []
    for path in kernel_modules():
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and "ui" in node.module.split("."):
                offenders.append(f"{path.name}: from {node.module}")
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if "ui" in alias.name.split("."):
                        offenders.append(f"{path.name}: import {alias.name}")
    assert not offenders, f"kernel modules reaching into the ui layer: {offenders}"


def test_everything_ui_lives_under_the_ui_package():
    """The old top-level locations stay empty — no surfaces/, static/,
    server.py or design_system.py creeping back at kernel level."""
    strays = []
    for stray in ("surfaces", "static", "server.py", "design_system.py"):
        if (IHSAN / stray).exists():
            strays.append(stray)
    assert not strays, f"ui artifacts outside ui/: {strays}"


def test_the_ui_package_contains_the_whole_layer():
    for expected in ("surfaces", "static", "server.py", "design_system.py", "__init__.py"):
        assert (IHSAN / "ui" / expected).exists(), f"ui/{expected} missing"
