"""Legacy imports resolve to Pivocut's implementation and shared module state."""
from __future__ import annotations

import importlib
import importlib.abc
import importlib.util
import sys

from pivocut import Job, Pipeline, PipelineOptions, __version__

__all__ = ["Job", "Pipeline", "PipelineOptions"]


class _LegacyLoader(importlib.abc.Loader):
    def __init__(self, target):
        self.target = target

    def create_module(self, spec):
        module = importlib.import_module(self.target)
        self.spec = module.__spec__
        return module

    def exec_module(self, module):
        module.__spec__ = self.spec

    def get_code(self, fullname):
        spec = importlib.util.find_spec(self.target)
        return spec.loader.get_code(self.target)


class _LegacyFinder(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if not fullname.startswith("hooky.") or fullname == "hooky.__main__":
            return None
        name = "pivocut" + fullname[len("hooky"):]
        spec = importlib.util.find_spec(name)
        if spec is None:
            return None
        return importlib.util.spec_from_loader(
            fullname, _LegacyLoader(name), is_package=spec.submodule_search_locations is not None)


sys.meta_path.insert(0, _LegacyFinder())
