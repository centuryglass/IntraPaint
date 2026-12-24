"""Tests for the reference cycle check's collector."""
import gc

from test import qt_cycles
from test.base_test_case import IntraPaintTestCase


class _Cycle:
    """An object that references itself, so only a cyclic collection frees it."""

    def __init__(self) -> None:
        self.itself = self


class TestQtCycles(IntraPaintTestCase):
    """Tests that a collection frees what it finds."""

    def test_collect_frees_the_last_garbage_item(self) -> None:
        """collect frees every cycle, including the one that holds the last item it examines."""
        qt_cycles.collect()  # Frees earlier garbage, so the cycle below is all the next collection finds.
        _Cycle()
        qt_cycles.collect()
        # A weak reference can't show this: the collector clears it even when gc.DEBUG_SAVEALL keeps the object.
        self.assertFalse(any(type(obj) is _Cycle for obj in gc.get_objects()))
