"""Checks a built IntraPaint wheel's tag and that it carries exactly one platform's native libraries.

CI's pip-install job (.github/workflows/ci.yml) runs this on each platform's wheel before installing it. It fails
unless:
- the wheel is tagged `cp311-abi3-<platform>`, with `<platform>` matching the given pattern. `setup.py` builds
  `image_fill` against the limited API, so one wheel serves every supported Python.
- the only directory under `intrapaint/lib/` is the given platform tag (`intrapaint/util/platform_tag.py`).
  `setup.py`'s `package_data` picks it, and the sdist carries every platform's.

Usage: python scripts/check_wheel.py WHEEL --lib-dir linux-x86_64 --platform 'manylinux_*_x86_64'
"""
import argparse
import fnmatch
import os
import sys
import zipfile

EXPECTED_PYTHON_TAG = 'cp311'
EXPECTED_ABI_TAG = 'abi3'
LIB_PREFIX = 'intrapaint/lib/'


def wheel_problems(wheel_path: str, lib_dir: str, platform_pattern: str) -> list[str]:
    """Returns a description of each way the wheel differs from what's expected, or an empty list."""
    problems: list[str] = []
    # A wheel's file name is name-version(-build)?-python-abi-platform.whl.
    python_tag, abi_tag, platform_tag = os.path.basename(wheel_path)[:-len('.whl')].split('-')[-3:]
    if (python_tag, abi_tag) != (EXPECTED_PYTHON_TAG, EXPECTED_ABI_TAG):
        problems.append(f'Python and ABI tags are {python_tag}-{abi_tag}, expected '
                        f'{EXPECTED_PYTHON_TAG}-{EXPECTED_ABI_TAG}.')
    if not fnmatch.fnmatchcase(platform_tag, platform_pattern):
        problems.append(f'Platform tag {platform_tag} does not match {platform_pattern}.')

    with zipfile.ZipFile(wheel_path) as wheel:
        names = wheel.namelist()
    lib_dirs = sorted({name[len(LIB_PREFIX):].split('/')[0] for name in names
                       if name.startswith(LIB_PREFIX) and '/' in name[len(LIB_PREFIX):]})
    if lib_dirs != [lib_dir]:
        problems.append(f'Library directories under {LIB_PREFIX} are {lib_dirs}, expected [{lib_dir!r}].')
    return problems


def main() -> None:
    """Checks the wheel named on the command line, and exits with status 1 if anything is wrong."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('wheel', help='path to the .whl file')
    parser.add_argument('--lib-dir', required=True, help='the one expected directory under intrapaint/lib/')
    parser.add_argument('--platform', required=True, help='fnmatch pattern for the wheel\'s platform tag')
    args = parser.parse_args()

    problems = wheel_problems(args.wheel, args.lib_dir, args.platform)
    for problem in problems:
        print(f'FAIL: {problem}')
    if problems:
        sys.exit(1)
    print(f'PASS: {os.path.basename(args.wheel)}')


if __name__ == '__main__':
    main()
