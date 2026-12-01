"""Import the repository's scripts/ modules in tests."""

import importlib.util
from pathlib import Path
from types import ModuleType

from tests.support.repository import ROOT


def load_script(name: str) -> ModuleType:
    """Import scripts/<name>.py as a module."""
    path: Path = ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"scripts_{name}", path)
    assert spec is not None, f"cannot load {path}"
    assert spec.loader is not None, f"cannot load {path}"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
