"""Fails on zero-argument calls of the config classes and `AppStateTracker`, which have no shared instance.

Code receives the configs and services it uses as arguments, and `AppServices` holds the application's instances
(`intrapaint/app_services.py`). A zero-argument call raises for the configs that need a file path, and builds a
separate, unconnected `A1111Config` or `AppStateTracker`. Reading the source catches calls that no test runs.
"""
import ast
from pathlib import Path

from test.base_test_case import IntraPaintTestCase

ROOT = Path(__file__).resolve().parent.parent
CHECKED_PATHS = ('intrapaint', 'test', 'scripts', 'conftest.py', 'IntraPaint.py')
SERVICE_CLASSES = ('AppConfig', 'Cache', 'KeyConfig', 'A1111Config', 'AppStateTracker')


class ServiceAccessorCallsTest(IntraPaintTestCase):
    """Keeps accessor-style calls of the configs and services out of the codebase."""

    def test_no_accessor_calls(self) -> None:
        """No source, test or script file calls a config class or `AppStateTracker` with no arguments."""
        found = []
        for checked in CHECKED_PATHS:
            path = ROOT / checked
            for file_path in sorted(path.rglob('*.py')) if path.is_dir() else [path]:
                relative = file_path.relative_to(ROOT).as_posix()
                tree = ast.parse(file_path.read_text(encoding='utf-8'), filename=relative)
                for node in ast.walk(tree):
                    if not isinstance(node, ast.Call) or len(node.args) > 0 or len(node.keywords) > 0:
                        continue
                    func = node.func
                    name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) \
                        else None
                    if name in SERVICE_CLASSES:
                        found.append(f'{relative}:{node.lineno}: {ast.unparse(func)}()')
        self.assertEqual([], found, 'Pass the config or service as an argument')
