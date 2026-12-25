"""What a test needs around it, with the standard library alone: a folder of its own, changes that undo themselves, and one
test for each row of a table.

    class Imports(FixtureCase):
        def test_reads_the_setting(self):
            self.monkeypatch.setenv("HYPNOMIX_HOME", str(self.tmp_path))      # both are undone when the test ends
            ...

        @cases("rate", [44100, 48000])                                        # two tests, each with its own folder and changes
        def test_sample_rate(self, rate):
            ...

CI runs every test file with `unittest` (tools/fasttest.py --runner unittest), which does not see pytest's functions and
fixtures at all, so a file must not need pytest. tests/test_cross_platform_ci_guardrails.py checks that none does.
"""
from __future__ import annotations

import functools
import importlib
import itertools
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


class Patches:
    """Changes to modules, environment variables and sys.path. `undo` takes them back, newest first."""

    def __init__(self):
        self._undo = []

    def setattr(self, target, name, value):
        """Replace an attribute that is there: `setattr(module, "name", value)`."""
        p = mock.patch.object(target, name, value)
        p.start()
        self._undo.append(p.stop)

    def setenv(self, name, value):
        self._remember(name)
        os.environ[name] = value

    def delenv(self, name, raising=True):
        """Take a variable away. With raising=False it may be missing already."""
        if raising and name not in os.environ:
            raise KeyError(name)
        self._remember(name)
        os.environ.pop(name, None)

    def _remember(self, name):
        # One variable at a time: mock.patch.dict empties os.environ for a moment, and a server thread may be reading it
        old = os.environ.get(name)
        self._undo.append(lambda: os.environ.pop(name, None) if old is None else os.environ.__setitem__(name, old))

    def syspath_prepend(self, path):
        before = sys.path[:]
        self._undo.append(lambda: sys.path.__setitem__(slice(None), before))
        sys.path.insert(0, str(path))
        importlib.invalidate_caches()

    def undo(self):
        while self._undo:
            self._undo.pop()()


def new_folder():
    """A fresh folder, by its real path (no /var -> /private/var link, no RUNNER~1 short name)."""
    return Path(tempfile.mkdtemp(prefix="hypnomix-test-")).resolve()


def cases(names, rows, ids=None):
    """Make one test of each row: `@cases("host, link", [("a", "b"), ...])`. Two of them on one test give every combination.

    `ids` names the rows: a list of words, or a function of the value."""
    names = tuple(n.strip() for n in names.split(",")) if isinstance(names, str) else tuple(names)
    table = []
    for i, row in enumerate(rows):
        values = (row,) if len(names) == 1 else tuple(row)
        if len(values) != len(names):
            raise ValueError(f"row {i} has {len(values)} values for {names}")
        label = ids[i] if isinstance(ids, (list, tuple)) else (ids or repr)(row)
        table.append((dict(zip(names, values)), label))
    if not table:
        raise ValueError(f"no rows for {names}: the test would never run")

    def mark(func):
        func._cases = [table] + getattr(func, "_cases", [])
        return func
    return mark


def _one_case(func, values):
    @functools.wraps(func)
    def test(self):
        return func(self, **values)
    del test.__wrapped__, test._cases          # a test that takes no values any more
    return test


class FixtureCase(unittest.TestCase):
    """A TestCase with a folder (`tmp_path`) and undoable changes (`monkeypatch`), each made the first time it is asked for."""

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        for name, func in list(vars(cls).items()):
            tables = getattr(func, "_cases", None)
            if not tables:
                continue
            delattr(cls, name)
            for i, combination in enumerate(itertools.product(*tables), 1):
                values = {k: v for part, _ in combination for k, v in part.items()}
                words = re.sub(r"[^A-Za-z0-9]+", "_", "_".join(str(label) for _, label in combination)).strip("_")[:40]
                test = _one_case(func, values)
                test.__name__ = f"{name}__{i:02d}" + (f"_{words}" if words else "")
                test.__qualname__ = f"{cls.__qualname__}.{test.__name__}"
                setattr(cls, test.__name__, test)

    @functools.cached_property
    def tmp_path(self):
        folder = new_folder()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)     # Windows keeps a file that is still open
        return folder

    @functools.cached_property
    def monkeypatch(self):
        patches = Patches()
        self.addCleanup(patches.undo)
        return patches
