"""Builds the Cython `image_fill` extension, and picks the platform's package data for a wheel.

`pyproject.toml` holds the package metadata. This file adds what it can't express:
- The `image_fill` extension. An installed build skips it with a warning when it fails to compile, so a machine with
  no C compiler still installs IntraPaint without the fill tools (`ToolController`). `python setup.py build_ext
  --inplace`, which `IntraPaint.py` and `scripts/build.sh` run in a checkout, still fails on a build error.
- Only the building platform's `intrapaint/lib/<platform tag>/` binaries, so every wheel is platform-specific.
"""
import importlib.util
import os

from Cython.Build import cythonize
from setuptools import Distribution, setup
from setuptools.command.build_ext import build_ext


def _platform_tag() -> str:
    """Returns `intrapaint/util/platform_tag.py`'s PLATFORM_TAG, loaded by path so the `intrapaint` package isn't."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'intrapaint', 'util', 'platform_tag.py')
    spec = importlib.util.spec_from_file_location('_intrapaint_platform_tag', path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.PLATFORM_TAG


class _BuildExt(build_ext):
    """Makes the extensions optional unless they build in place."""

    def run(self) -> None:
        for extension in self.extensions:
            extension.optional = not self.inplace
        super().run()


class _BinaryDistribution(Distribution):
    """Tags the wheel for the building platform even without `image_fill`, since it carries that platform's `lib/`."""

    def has_ext_modules(self) -> bool:
        return True


setup(
    distclass=_BinaryDistribution,
    cmdclass={'build_ext': _BuildExt},
    ext_modules=cythonize('intrapaint/util/visual/image_fill.py'),
    # Only the files listed here ship. The default would also add every file in the sdist, including other platforms'
    # libraries.
    include_package_data=False,
    package_data={'intrapaint': ['resources/**/*', f'lib/{_platform_tag()}/*']},
)
