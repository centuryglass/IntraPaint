"""IntraPaint's version number, the one place it is written down.

release-please rewrites the `__version__` line, the only one carrying its version annotation
(`release-please-config.json`, `extra-files`). `pyproject.toml` reads it as the package version, so it stays a plain
string literal that setuptools can read without importing the package.
"""

__version__ = '2.0.0'  # x-release-please-version
