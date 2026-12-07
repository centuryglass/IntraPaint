"""Tests that the dependency ranges in `pyproject.toml` admit the exact pins in the requirements files.

`requirements.txt` is the lock for checkouts, CI and bundles, and `pyproject.toml` holds the ranges `pip install .`
resolves. A pin bump that leaves its range behind fails here.
"""
import os
import tomllib

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version

from test.base_test_case import IntraPaintTestCase, PROJECT_ROOT


def _read_pins(file_name: str) -> dict[str, Version]:
    """Returns the `name==version` pins in a requirements file, by canonical name. Other lines are skipped."""
    pins: dict[str, Version] = {}
    with open(os.path.join(PROJECT_ROOT, file_name), encoding='utf-8') as file:
        for line in file:
            line = line.split('#', 1)[0].strip()
            if not line or line.startswith('-'):
                continue
            requirement = Requirement(line)
            specifiers = list(requirement.specifier)
            if len(specifiers) == 1 and specifiers[0].operator == '==':
                pins[canonicalize_name(requirement.name)] = Version(specifiers[0].version)
    return pins


def _by_name(requirements: list[str]) -> dict[str, Requirement]:
    parsed = [Requirement(requirement) for requirement in requirements]
    return {canonicalize_name(requirement.name): requirement for requirement in parsed}


class PyprojectDependenciesTest(IntraPaintTestCase):
    """The `pyproject.toml` ranges and the requirements files' pins agree."""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        with open(os.path.join(PROJECT_ROOT, 'pyproject.toml'), 'rb') as file:
            pyproject = tomllib.load(file)
        cls.dependencies = _by_name(pyproject['project']['dependencies'])
        cls.build_requirements = _by_name(pyproject['build-system']['requires'])
        cls.theme_requirements = _by_name(pyproject['project']['optional-dependencies']['themes'])
        cls.pins = _read_pins('requirements.txt')
        cls.optional_pins = _read_pins('optional-requirements.txt')

    def test_pins_satisfy_ranges(self) -> None:
        """Every pin in requirements.txt falls in its runtime or build range."""
        for name, version in self.pins.items():
            with self.subTest(package=name):
                requirement = self.dependencies.get(name) or self.build_requirements.get(name)
                self.assertIsNotNone(requirement, f'{name} is pinned in requirements.txt, but pyproject.toml '
                                                  'lists it in neither [project].dependencies nor '
                                                  '[build-system].requires')
                assert requirement is not None
                self.assertIn(version, requirement.specifier,
                              f'requirements.txt pins {name}=={version}, outside pyproject.toml\'s range '
                              f'"{requirement.specifier}"')

    def test_dependencies_are_pinned(self) -> None:
        """Every runtime dependency has a pin in requirements.txt."""
        for name in self.dependencies:
            with self.subTest(package=name):
                self.assertIn(name, self.pins, f'pyproject.toml depends on {name}, which requirements.txt doesn\'t pin')

    def test_theme_pins_satisfy_ranges(self) -> None:
        """Every package in the `themes` extra has a pin in optional-requirements.txt inside its range."""
        for name, requirement in self.theme_requirements.items():
            with self.subTest(package=name):
                self.assertIn(name, self.optional_pins,
                              f'The themes extra lists {name}, which optional-requirements.txt doesn\'t pin')
                self.assertIn(self.optional_pins[name], requirement.specifier,
                              f'optional-requirements.txt pins {name}=={self.optional_pins[name]}, outside the '
                              f'themes extra\'s range "{requirement.specifier}"')
