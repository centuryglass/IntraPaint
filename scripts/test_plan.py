"""Loads and validates the manual test plan: the area files under doc/testing/, its fixtures and its retired IDs.

The plan's format is described in doc/testing/README.md. Every scalar in a plan file loads as a string, so a commit hash
or a step that YAML would read as a number or a boolean stays as written.

Usage:
    python scripts/test_plan.py check            # print every problem in the plan and exit 1 if there are any
    python scripts/test_plan.py pending          # count each area's cases and the topics with no cases yet
    python scripts/test_plan.py pending tool     # list those topics, for the areas at or under `tool`
"""
import argparse
import os
import re
import sys
from dataclasses import dataclass, field
from typing import Any, Optional

import yaml

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLAN_DIR = os.path.join(PROJECT_DIR, 'doc', 'testing')
FIXTURES_PATH = os.path.join(PROJECT_DIR, 'test', 'resources', 'test_plan', 'fixtures.yaml')
RETIRED_FILE_NAME = 'retired.yaml'

AREA_FIELDS_REQUIRED = ('area', 'title', 'written_against')
AREA_FIELDS_OPTIONAL = ('cases', 'pending')  # An area has at least one of them.
CASE_FIELDS_REQUIRED = ('id', 'title', 'priority', 'backend', 'steps', 'expect')
CASE_FIELDS_OPTIONAL = ('platforms', 'fixtures', 'manual_only')
FIXTURE_FIELDS_REQUIRED = ('name', 'description')
FIXTURE_FIELDS_OPTIONAL = ('file', 'setup')
RETIRED_FIELDS_REQUIRED = ('id', 'reason')

PRIORITIES = ('core', 'standard', 'edge')
BACKENDS = ('none', 'mock', 'comfyui', 'webui', 'any')
PLATFORMS = ('all', 'windows', 'linux-x11', 'linux-wayland', 'macos')
PLATFORM_ALL = 'all'

# An area is a help ID: dot-separated lowercase names, such as `tool.fill`. A case ID is its area and a 3-digit number.
AREA_PATTERN = re.compile(r'[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*')
CASE_ID_PATTERN = re.compile(r'(?P<area>[a-z][a-z0-9_.]*):\d{3}')
FIXTURE_NAME_PATTERN = re.compile(r'[a-z][a-z0-9_]*')
COMMIT_PATTERN = re.compile(r'[0-9a-f]{7,40}')


class PlanLoader(yaml.SafeLoader):  # pylint: disable=too-many-ancestors
    """A YAML loader that reads every scalar as a string and rejects a mapping that repeats a key."""

    yaml_implicit_resolvers: dict[Any, Any] = {}

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        """Builds a mapping, raising on a repeated key that `yaml.SafeLoader` would silently overwrite."""
        seen: set[Any] = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)
            if key in seen:
                raise yaml.constructor.ConstructorError('while constructing a mapping', node.start_mark,
                                                        f'found duplicate key "{key}"', key_node.start_mark)
            seen.add(key)
        return super().construct_mapping(node, deep=deep)


@dataclass
class Case:
    """One test case, as loaded from an area file."""
    id: str
    title: str
    priority: str
    backend: str
    steps: list[str]
    expect: list[str]
    platforms: list[str] = field(default_factory=lambda: [PLATFORM_ALL])
    fixtures: list[str] = field(default_factory=list)
    manual_only: Optional[str] = None


@dataclass
class Area:
    """One area file's contents."""
    path: str
    area: str
    title: str
    written_against: str
    cases: list[Case]
    pending: list[str] = field(default_factory=list)


@dataclass
class Plan:
    """Every area, fixture name and retired ID, with the problems found while loading them."""
    areas: list[Area] = field(default_factory=list)
    fixtures: set[str] = field(default_factory=set)
    retired: set[str] = field(default_factory=set)
    problems: list[str] = field(default_factory=list)


def _load_yaml(path: str, problems: list[str]) -> Any:
    """Returns a YAML file's contents, or None after recording a problem if it can't be read or parsed."""
    try:
        with open(path, encoding='utf-8') as file:
            return yaml.load(file, Loader=PlanLoader)
    except (OSError, yaml.YAMLError) as err:
        problems.append(f'{path}: {err}')
        return None


def _check_fields(where: str, data: Any, required: tuple[str, ...], optional: tuple[str, ...],
                  problems: list[str]) -> bool:
    """Records unknown and missing fields in a mapping, returning whether it is a mapping with every required field."""
    if not isinstance(data, dict):
        problems.append(f'{where}: expected a mapping of fields')
        return False
    for key in data:
        if key not in required and key not in optional:
            problems.append(f'{where}: unknown field "{key}"')
    missing = [key for key in required if key not in data]
    for key in missing:
        problems.append(f'{where}: missing field "{key}"')
    return not missing


def _string(where: str, name: str, value: Any, problems: list[str]) -> str:
    """Returns a non-empty string field, recording a problem and returning '' if it is anything else."""
    if not isinstance(value, str) or not value.strip():
        problems.append(f'{where}: "{name}" must be non-empty text')
        return ''
    return value


def _string_list(where: str, name: str, value: Any, problems: list[str], allow_empty: bool = False) -> list[str]:
    """Returns a list of non-empty strings, recording a problem for a non-list, an empty list or a bad item."""
    if not isinstance(value, list) or (not value and not allow_empty):
        problems.append(f'{where}: "{name}" must be a{"" if allow_empty else " non-empty"} list')
        return []
    items = []
    for index, item in enumerate(value):
        if not isinstance(item, str) or not item.strip():
            problems.append(f'{where}: "{name}" item {index + 1} must be non-empty text')
        else:
            items.append(item)
    return items


def _enum(where: str, name: str, value: str, options: tuple[str, ...], problems: list[str]) -> None:
    if value and value not in options:
        problems.append(f'{where}: "{name}" is "{value}", not one of {", ".join(options)}')


def load_fixtures(fixtures_path: str, problems: list[str]) -> set[str]:
    """Returns the fixture names defined in a fixtures file, recording any problem in its entries."""
    data = _load_yaml(fixtures_path, problems)
    if data is None:
        return set()
    if not _check_fields(fixtures_path, data, ('fixtures',), (), problems):
        return set()
    entries = data['fixtures']
    if not isinstance(entries, list):
        problems.append(f'{fixtures_path}: "fixtures" must be a list')
        return set()
    names: set[str] = set()
    fixture_dir = os.path.dirname(fixtures_path)
    for index, entry in enumerate(entries):
        where = f'{fixtures_path}: fixture {index + 1}'
        if not _check_fields(where, entry, FIXTURE_FIELDS_REQUIRED, FIXTURE_FIELDS_OPTIONAL, problems):
            continue
        name = _string(where, 'name', entry['name'], problems)
        _string(where, 'description', entry['description'], problems)
        if name:
            where = f'{fixtures_path}: fixture "{name}"'
            if not FIXTURE_NAME_PATTERN.fullmatch(name):
                problems.append(f'{where}: a name is lowercase letters, digits and underscores')
            if name in names:
                problems.append(f'{where}: defined twice')
            names.add(name)
        if 'file' in entry:
            file_name = _string(where, 'file', entry['file'], problems)
            if file_name and not os.path.isfile(os.path.join(fixture_dir, file_name)):
                problems.append(f'{where}: file "{file_name}" is not in {fixture_dir}')
        if 'setup' in entry:
            _string_list(where, 'setup', entry['setup'], problems)
    return names


def load_retired(retired_path: str, problems: list[str]) -> set[str]:
    """Returns the retired case IDs, recording any problem in the file's entries."""
    data = _load_yaml(retired_path, problems)
    if data is None:
        return set()
    if not _check_fields(retired_path, data, ('retired',), (), problems):
        return set()
    entries = data['retired']
    if not isinstance(entries, list):
        problems.append(f'{retired_path}: "retired" must be a list')
        return set()
    retired: set[str] = set()
    for index, entry in enumerate(entries):
        where = f'{retired_path}: entry {index + 1}'
        if not _check_fields(where, entry, RETIRED_FIELDS_REQUIRED, (), problems):
            continue
        case_id = _string(where, 'id', entry['id'], problems)
        _string(where, 'reason', entry['reason'], problems)
        if case_id and not CASE_ID_PATTERN.fullmatch(case_id):
            problems.append(f'{where}: "{case_id}" is not a case ID')
        if case_id in retired:
            problems.append(f'{where}: "{case_id}" is listed twice')
        retired.add(case_id)
    return retired


def area_for_path(plan_dir: str, path: str) -> str:
    """Returns the area an area file's path names: `tool/fill.yaml` holds `tool.fill`."""
    relative = os.path.relpath(path, plan_dir)
    return os.path.splitext(relative)[0].replace(os.sep, '.')


def _load_case(where: str, data: Any, area: str, problems: list[str]) -> Optional[Case]:
    if not _check_fields(where, data, CASE_FIELDS_REQUIRED, CASE_FIELDS_OPTIONAL, problems):
        return None
    case_id = _string(where, 'id', data['id'], problems)
    if case_id:
        where = f'{where} ({case_id})'
        match = CASE_ID_PATTERN.fullmatch(case_id)
        if match is None:
            problems.append(f'{where}: an ID is the area, a colon and three digits, such as "{area}:001"')
        elif match.group('area') != area:
            problems.append(f'{where}: the ID is outside the file\'s area "{area}"')
    case = Case(id=case_id,
                title=_string(where, 'title', data['title'], problems),
                priority=_string(where, 'priority', data['priority'], problems),
                backend=_string(where, 'backend', data['backend'], problems),
                steps=_string_list(where, 'steps', data['steps'], problems),
                expect=_string_list(where, 'expect', data['expect'], problems))
    _enum(where, 'priority', case.priority, PRIORITIES, problems)
    _enum(where, 'backend', case.backend, BACKENDS, problems)
    if 'platforms' in data:
        case.platforms = _string_list(where, 'platforms', data['platforms'], problems)
        for platform in case.platforms:
            _enum(where, 'platforms', platform, PLATFORMS, problems)
        if PLATFORM_ALL in case.platforms and len(case.platforms) > 1:
            problems.append(f'{where}: "platforms" lists "{PLATFORM_ALL}" with other platforms')
    if 'fixtures' in data:
        case.fixtures = _string_list(where, 'fixtures', data['fixtures'], problems)
    if 'manual_only' in data:
        case.manual_only = _string(where, 'manual_only', data['manual_only'], problems)
    return case


def load_area(plan_dir: str, path: str, problems: list[str]) -> Optional[Area]:
    """Loads one area file, recording its problems. Returns None if it can't be read or lacks a required field."""
    data = _load_yaml(path, problems)
    if data is None:
        return None
    if not _check_fields(path, data, AREA_FIELDS_REQUIRED, AREA_FIELDS_OPTIONAL, problems):
        return None
    area_name = _string(path, 'area', data['area'], problems)
    expected_area = area_for_path(plan_dir, path)
    if area_name and not AREA_PATTERN.fullmatch(area_name):
        problems.append(f'{path}: area "{area_name}" is not lowercase names joined by dots')
    elif area_name and area_name != expected_area:
        problems.append(f'{path}: area "{area_name}" doesn\'t match the file\'s path, which names "{expected_area}"')
    written_against = _string(path, 'written_against', data['written_against'], problems)
    if written_against and not COMMIT_PATTERN.fullmatch(written_against):
        problems.append(f'{path}: "written_against" must be a commit hash')
    if 'cases' not in data and 'pending' not in data:
        problems.append(f'{path}: needs "cases", "pending" or both')
    pending = _string_list(path, 'pending', data['pending'], problems) if 'pending' in data else []
    cases_data = data.get('cases', [])
    if not isinstance(cases_data, list) or ('cases' in data and not cases_data):
        problems.append(f'{path}: "cases" must be a non-empty list')
        cases_data = []
    cases = []
    for index, case_data in enumerate(cases_data):
        case = _load_case(f'{path}: case {index + 1}', case_data, area_name, problems)
        if case is not None:
            cases.append(case)
    return Area(path=path, area=area_name, title=_string(path, 'title', data['title'], problems),
                written_against=written_against, cases=cases, pending=pending)


def area_paths(plan_dir: str) -> list[str]:
    """Returns the path of every area file under the plan directory: each .yaml file except the retired IDs."""
    paths = []
    for directory, _, file_names in os.walk(plan_dir):
        for file_name in file_names:
            path = os.path.join(directory, file_name)
            if file_name.endswith('.yaml') and path != os.path.join(plan_dir, RETIRED_FILE_NAME):
                paths.append(path)
    return sorted(paths)


def load_plan(plan_dir: str = PLAN_DIR, fixtures_path: str = FIXTURES_PATH) -> Plan:
    """Loads and validates every area file, the fixtures and the retired IDs. `Plan.problems` lists what is wrong."""
    plan = Plan()
    plan.fixtures = load_fixtures(fixtures_path, plan.problems)
    plan.retired = load_retired(os.path.join(plan_dir, RETIRED_FILE_NAME), plan.problems)
    seen: dict[str, str] = {}
    for path in area_paths(plan_dir):
        area = load_area(plan_dir, path, plan.problems)
        if area is None:
            continue
        plan.areas.append(area)
        for case in area.cases:
            if not case.id:
                continue
            if case.id in seen:
                plan.problems.append(f'{path}: case {case.id} is already defined in {seen[case.id]}')
            else:
                seen[case.id] = path
            if case.id in plan.retired:
                plan.problems.append(f'{path}: case {case.id} reuses a retired ID')
            for fixture in case.fixtures:
                if fixture not in plan.fixtures:
                    plan.problems.append(f'{path}: case {case.id} uses unknown fixture "{fixture}"')
    return plan


def _check(_args: argparse.Namespace) -> int:
    plan = load_plan()
    for problem in plan.problems:
        print(problem.replace(PROJECT_DIR + os.sep, ''))
    if plan.problems:
        print(f'{len(plan.problems)} problem(s) in the test plan.')
        return 1
    case_count = sum(len(area.cases) for area in plan.areas)
    pending_count = sum(len(area.pending) for area in plan.areas)
    print(f'Test plan OK: {len(plan.areas)} area(s), {case_count} case(s), {pending_count} pending topic(s), '
          f'{len(plan.fixtures)} fixture(s).')
    return 0


def pending_report(plan: Plan, prefix: str = '') -> list[str]:
    """Returns the lines that report pending topics: counts for every area, or the topics at or under one area.

    Parameters
    ----------
    plan: Plan
        The loaded test plan.
    prefix: str
        An area, such as `tool.fill` or `tool`. Empty for the counts of every area.

    Returns
    -------
    list[str]
        The report's lines, or an empty list if no area matches the prefix.
    """
    areas = [area for area in plan.areas if not prefix or area.area == prefix or area.area.startswith(f'{prefix}.')]
    if not areas:
        return []
    if prefix:
        lines = []
        for area in areas:
            lines.append(f'{area.area}: {len(area.cases)} case(s), {len(area.pending)} pending')
            lines += [f'  - {topic}' for topic in area.pending]
        return lines
    width = max(len(area.area) for area in areas)
    lines = [f'{"area":<{width}}  cases  pending']
    lines += [f'{area.area:<{width}}  {len(area.cases):>5}  {len(area.pending):>7}' for area in areas]
    lines.append(f'{"total":<{width}}  {sum(len(area.cases) for area in areas):>5}  '
                 f'{sum(len(area.pending) for area in areas):>7}')
    return lines


def _pending(args: argparse.Namespace) -> int:
    lines = pending_report(load_plan(), args.area)
    if not lines:
        print(f'No area is at or under "{args.area}".')
        return 1
    print('\n'.join(lines))
    return 0


def main() -> None:
    """Runs the subcommand named on the command line."""
    parser = argparse.ArgumentParser(description=__doc__.split('\n', maxsplit=1)[0])
    subcommands = parser.add_subparsers(dest='command', required=True)
    subcommands.add_parser('check', help='print every problem in the plan, and exit 1 if there are any'
                           ).set_defaults(run=_check)
    pending_parser = subcommands.add_parser('pending', help='report the topics that have no cases yet')
    pending_parser.add_argument('area', nargs='?', default='', help='list the topics of this area and those under it')
    pending_parser.set_defaults(run=_pending)
    args = parser.parse_args()
    sys.exit(args.run(args))


if __name__ == '__main__':
    main()
