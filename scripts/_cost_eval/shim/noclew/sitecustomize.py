"""E5 ``noclewstub`` cross-check: SciTeX session + io run, but Clew does not exist.

Since scitex-clew 0.30.0 the ``noclew`` baseline uses Clew's supported
whole-capture switch ``SCITEX_CLEW_CAPTURE=0``; this stub is kept as a
cross-check (``--extra-conditions noclewstub``): it also removes Clew's import
and makes explicit Clew calls no-ops.

Put on ``PYTHONPATH`` ONLY for the ``noclewstub`` condition (every Python process
of the run inherits it, including notebook kernels). It serves ``scitex_clew``
and all its submodules as an inert stub, so:

* the ``scitex_io.observers`` / ``scitex_session.observers`` entry points
  resolve to no-op registrars -> no lineage hooks, no audit-hook capture;
* explicit Clew calls in a script (``clew.add_claim`` ...) do nothing and
  touch no store.

Why it existed: scitex-clew <= 0.29 had no whole-capture off switch
(``SCITEX_CLEW_AUDIT_CAPTURE=0`` / ``SCITEX_CLEW_EXTERNAL_CAPTURE=0`` only
turn off the ``open`` audit capture; stx.io lineage and session records
remain), and project scripts import Clew directly. The harness checks the
stub took effect: a ``noclewstub`` unit must leave its store empty.

The site's own ``sitecustomize`` (if any) still runs: it is chained below.
"""

import importlib.abc
import importlib.machinery
import os
import sys

_STUB = "scitex_clew"


class _Noop:
    """Callable, attribute-closed, empty, falsy, usable as a context manager."""

    def __call__(self, *args, **kwargs):
        return self

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return self

    def __iter__(self):
        return iter(())

    def __bool__(self):
        return False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


NOOP = _Noop()


def _module_getattr(name):
    """PEP 562 module ``__getattr__``. Kept in the module's dict, not on a
    ModuleType subclass: a lazy importer (scitex's umbrella wraps loaders in
    ``importlib.util.LazyLoader``) resets ``module.__class__`` to ModuleType."""
    if name.startswith("__"):
        raise AttributeError(name)
    return NOOP


class _StubFinder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == _STUB or fullname.startswith(_STUB + "."):
            return importlib.machinery.ModuleSpec(fullname, self, is_package=True)
        return None

    def create_module(self, spec):
        return None  # default module creation

    def exec_module(self, module):
        module.__path__ = []
        module.__version__ = "0+e5-noclew-stub"
        module.__getattr__ = _module_getattr


sys.meta_path.insert(0, _StubFinder())


def _chain_site_sitecustomize() -> None:
    here = os.path.dirname(os.path.abspath(__file__))
    for entry in sys.path:
        d = os.path.abspath(entry or ".")
        cand = os.path.join(d, "sitecustomize.py")
        if d != here and os.path.isfile(cand):
            with open(cand, encoding="utf-8") as fh:
                code = compile(fh.read(), cand, "exec")
            exec(code, {"__name__": "sitecustomize", "__file__": cand})
            return


_chain_site_sitecustomize()
