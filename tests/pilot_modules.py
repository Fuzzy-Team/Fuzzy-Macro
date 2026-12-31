"""Loads a module from features/ the way modules.misc.testing_library does, but from the checkout."""
import importlib
import importlib.util
from pathlib import Path
import sys

FEATURES = Path(__file__).resolve().parents[1] / "features"


def load(feature_id, name=None):
    """The entry module, or one of its siblings by name."""
    package = "_fuzzy_feature_" + feature_id
    if package not in sys.modules:
        folder = FEATURES / feature_id
        spec = importlib.util.spec_from_file_location(
            package, str(folder / "entry.py"), submodule_search_locations=[str(folder)])
        module = importlib.util.module_from_spec(spec)
        sys.modules[package] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            del sys.modules[package]
            raise
    return importlib.import_module(package + "." + name) if name else sys.modules[package]
