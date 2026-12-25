"""Fails on direct layout item calls: `QLayout.itemAt`, `QLayout.takeAt` and `QGridLayout.itemAtPosition`.

- The wrapper that `itemAt` and `itemAtPosition` return stays alive with the layout, registered at the item's address.
  If the item's widget moves to another layout, is unparented or is deleted while the layout lives on, Qt frees the
  item without PySide knowing, and the stale wrapper corrupts the heap. Use `intrapaint.util.layout.layout_contents` or
  `QLayout.indexOf` instead. `test/util/layout_test.py` pins that PySide still keeps these wrappers.
- The item that `takeAt` returns is never deleted unless the caller does it. Use `intrapaint.util.layout.take_item` or
  `take_items`, which delete it; `take_item`'s docstring says what goes wrong otherwise.
"""
import ast
from pathlib import Path

from test.base_test_case import IntraPaintTestCase

ROOT = Path(__file__).resolve().parent.parent
CHECKED_DIRS = ('intrapaint', 'test', 'scripts')
BANNED_METHODS = ('itemAt', 'itemAtPosition', 'takeAt')

ALLOWED_CALLS = {
    # Receivers that are not layouts. `QListWidget.itemAt(QPoint)` returns a model item, and is safe.
    ('intrapaint/ui/panel/mypaint_brush_grid.py', 'self.itemAt'),
    ('intrapaint/ui/panel/mypaint_brush_panel.py', 'self._grid.itemAt'),
    # Deletes the item it takes:
    ('intrapaint/util/layout.py', 'layout.takeAt'),
    # Pins the PySide behavior this test guards against:
    ('test/util/layout_test.py', 'row.itemAt'),
}


class LayoutItemCallsTest(IntraPaintTestCase):
    """Keeps raw layout item calls out of the codebase."""

    def test_no_layout_item_calls(self) -> None:
        """No source, test or script file calls a layout method whose items are easily mishandled."""
        found = []
        for directory in CHECKED_DIRS:
            for path in sorted((ROOT / directory).rglob('*.py')):
                relative = path.relative_to(ROOT).as_posix()
                tree = ast.parse(path.read_text(encoding='utf-8'), filename=relative)
                for node in ast.walk(tree):
                    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                            and node.func.attr in BANNED_METHODS):
                        receiver = ast.unparse(node.func)
                        if (relative, receiver) not in ALLOWED_CALLS:
                            found.append(f'{relative}:{node.lineno}: {receiver}()')
        self.assertEqual([], found, 'Use layout_contents or QLayout.indexOf instead of itemAt/itemAtPosition, and '
                                    'take_item or take_items instead of takeAt')
