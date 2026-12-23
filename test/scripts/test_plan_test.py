"""Tests scripts/test_plan.py on the committed test plan and on malformed plans written to a temporary directory."""
import importlib.util
import os
import tempfile
import textwrap
from typing import Optional

from test.base_test_case import IntraPaintTestCase, PROJECT_ROOT

_SPEC = importlib.util.spec_from_file_location('test_plan', os.path.join(PROJECT_ROOT, 'scripts', 'test_plan.py'))
assert _SPEC is not None and _SPEC.loader is not None
test_plan = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(test_plan)

FIXTURES = """
    fixtures:
      - name: blank
        description: A blank image.
      - name: photo
        description: A photo.
        file: photo.png
        setup:
          - Open photo.png.
"""

CASE = """
      - id: tool.fill:001
        title: Fills
        priority: core
        backend: none
        platforms: [linux-x11, windows]
        fixtures: [blank, photo]
        steps:
          - Click.
        expect:
          - It fills.
        manual_only: Needs a person to judge the color.
"""

AREA_HEADER = """
    area: tool.fill
    title: Fill tool
    written_against: 1234567
    cases:
"""

PENDING_AREA = """
    area: tool.fill
    title: Fill tool
    written_against: 1234567
    pending:
      - Straight lines
      - Tablet pressure
"""


class TestPlanTest(IntraPaintTestCase):
    """`test_plan.load_plan` accepts the committed plan and reports each kind of malformed input."""

    def setUp(self) -> None:
        super().setUp()
        self._temp_dir = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        self.plan_dir = os.path.join(self._temp_dir.name, 'plan')
        self.fixtures_path = os.path.join(self._temp_dir.name, 'fixtures', 'fixtures.yaml')
        self._write(self.fixtures_path, FIXTURES)
        self._write(os.path.join(self._temp_dir.name, 'fixtures', 'photo.png'), '')
        self._write(os.path.join(self.plan_dir, 'retired.yaml'), 'retired: []')

    def tearDown(self) -> None:
        self._temp_dir.cleanup()
        super().tearDown()

    @staticmethod
    def _write(path: str, text: str) -> None:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as file:
            file.write(textwrap.dedent(text))

    def _write_area(self, relative_path: str = 'tool/fill.yaml', header: str = AREA_HEADER, cases: str = CASE) -> None:
        self._write(os.path.join(self.plan_dir, relative_path), textwrap.dedent(header) + textwrap.dedent(cases))

    def _problems(self) -> list[str]:
        return test_plan.load_plan(self.plan_dir, self.fixtures_path).problems

    def _assert_one_problem(self, expected: str, case: Optional[str] = None, header: str = AREA_HEADER,
                            relative_path: str = 'tool/fill.yaml') -> None:
        """Writes one area file and asserts the plan has exactly one problem, which contains `expected`."""
        self._write_area(relative_path, header, CASE if case is None else case)
        problems = self._problems()
        self.assertEqual(len(problems), 1, problems)
        self.assertIn(expected, problems[0])

    def test_committed_plan_is_valid(self) -> None:
        """The committed plan, fixtures and retired IDs have no problems."""
        plan = test_plan.load_plan()
        self.assertEqual(plan.problems, [])
        self.assertTrue(plan.areas)

    def test_valid_plan_loads(self) -> None:
        """A well-formed area loads with every field, and every scalar stays a string."""
        self._write_area()
        plan = test_plan.load_plan(self.plan_dir, self.fixtures_path)
        self.assertEqual(plan.problems, [])
        (area,) = plan.areas
        self.assertEqual(area.written_against, '1234567')
        (case,) = area.cases
        self.assertEqual(case.platforms, ['linux-x11', 'windows'])
        self.assertEqual(case.fixtures, ['blank', 'photo'])
        self.assertEqual(plan.fixtures, {'blank', 'photo'})

    def test_area_with_only_pending_topics(self) -> None:
        """An area file may list pending topics and no cases."""
        self._write_area(header=PENDING_AREA, cases='')
        plan = test_plan.load_plan(self.plan_dir, self.fixtures_path)
        self.assertEqual(plan.problems, [])
        (area,) = plan.areas
        self.assertEqual(area.cases, [])
        self.assertEqual(area.pending, ['Straight lines', 'Tablet pressure'])

    def test_area_with_neither_cases_nor_pending(self) -> None:
        """An area file with no cases and no pending topics is a problem."""
        self._assert_one_problem('needs "cases", "pending" or both', case='', header=AREA_HEADER.replace('cases:', ''))

    def test_empty_cases(self) -> None:
        """An empty case list is a problem, since the field should be left out."""
        self._assert_one_problem('"cases" must be a non-empty list', case='',
                                 header=PENDING_AREA.replace('pending:', 'cases: []\n    pending:'))

    def test_empty_pending(self) -> None:
        """An empty pending list is a problem, since the field should be removed with its last topic."""
        self._assert_one_problem('"pending" must be a non-empty list',
                                 header=AREA_HEADER.replace('cases:', 'pending: []\n    cases:'))

    def test_pending_report(self) -> None:
        """The report counts every area without a prefix, and lists the topics at or under one with it."""
        self._write_area()
        self._write_area('tool/brush.yaml', PENDING_AREA.replace('tool.fill', 'tool.brush'), '')
        self._write_area('toolbar.yaml', PENDING_AREA.replace('tool.fill', 'toolbar'), '')
        plan = test_plan.load_plan(self.plan_dir, self.fixtures_path)
        self.assertEqual(plan.problems, [])
        counts = [line.split() for line in test_plan.pending_report(plan)]
        self.assertEqual(counts, [['area', 'cases', 'pending'], ['tool.brush', '0', '2'], ['tool.fill', '1', '0'],
                                  ['toolbar', '0', '2'], ['total', '1', '4']])
        self.assertEqual(test_plan.pending_report(plan, 'tool'),
                         ['tool.brush: 0 case(s), 2 pending', '  - Straight lines', '  - Tablet pressure',
                          'tool.fill: 1 case(s), 0 pending'])
        self.assertEqual(test_plan.pending_report(plan, 'too'), [])

    def test_unknown_area_field(self) -> None:
        """An area file with a field the format doesn't define is a problem."""
        self._assert_one_problem('unknown field "owner"', header=AREA_HEADER.replace('    cases:', '    owner: me\n    cases:'))

    def test_unknown_case_field(self) -> None:
        """A case with a field the format doesn't define is a problem."""
        self._assert_one_problem('unknown field "notes"', CASE.replace('priority:', 'notes: x\n        priority:'))

    def test_missing_field(self) -> None:
        """A case without a required field is a problem."""
        self._assert_one_problem('missing field "backend"', CASE.replace('        backend: none\n', ''))

    def test_missing_area_field(self) -> None:
        """An area file without a required field is a problem."""
        self._assert_one_problem('missing field "written_against"',
                                 header=AREA_HEADER.replace('    written_against: 1234567\n', ''))

    def test_bad_priority(self) -> None:
        """A priority outside the allowed values is a problem."""
        self._assert_one_problem('"priority" is "high"', CASE.replace('priority: core', 'priority: high'))

    def test_bad_backend(self) -> None:
        """A backend outside the allowed values is a problem."""
        self._assert_one_problem('"backend" is "forge"', CASE.replace('backend: none', 'backend: forge'))

    def test_bad_platform(self) -> None:
        """A platform outside the allowed values is a problem."""
        self._assert_one_problem('"platforms" is "linux"', CASE.replace('linux-x11', 'linux'))

    def test_all_platforms_with_others(self) -> None:
        """"all" alongside a named platform is a problem."""
        self._assert_one_problem('lists "all" with other platforms', CASE.replace('linux-x11', 'all'))

    def test_duplicate_id(self) -> None:
        """Two cases with the same ID are a problem."""
        self._assert_one_problem('tool.fill:001 is already defined', CASE + CASE)

    def test_id_outside_area(self) -> None:
        """A case whose ID names another area is a problem."""
        self._assert_one_problem('outside the file\'s area', CASE.replace('tool.fill:001', 'tool.brush:001'))

    def test_malformed_id(self) -> None:
        """A case ID without a three-digit number is a problem."""
        self._assert_one_problem('an ID is the area', CASE.replace('tool.fill:001', 'tool.fill:1'))

    def test_area_does_not_match_path(self) -> None:
        """An area file whose area differs from the one its path names is a problem."""
        self._assert_one_problem('doesn\'t match the file\'s path', relative_path='tool/brush.yaml')

    def test_reused_retired_id(self) -> None:
        """A case that uses a retired ID is a problem."""
        self._write(os.path.join(self.plan_dir, 'retired.yaml'), """
            retired:
              - id: tool.fill:001
                reason: Merged into tool.fill:002.
        """)
        self._assert_one_problem('reuses a retired ID')

    def test_unknown_fixture(self) -> None:
        """A case that names a fixture the fixtures file doesn't define is a problem."""
        self._assert_one_problem('unknown fixture "night_sky"', CASE.replace('blank, photo', 'blank, night_sky'))

    def test_missing_fixture_file(self) -> None:
        """A fixture whose file isn't in the fixtures directory is a problem."""
        os.remove(os.path.join(self._temp_dir.name, 'fixtures', 'photo.png'))
        self._assert_one_problem('file "photo.png" is not in')

    def test_empty_steps(self) -> None:
        """A case with an empty steps list is a problem."""
        self._assert_one_problem('"steps" must be a non-empty list',
                                 CASE.replace('steps:\n          - Click.', 'steps: []'))

    def test_empty_expect(self) -> None:
        """A case with an empty expect list is a problem."""
        self._assert_one_problem('"expect" must be a non-empty list',
                                 CASE.replace('expect:\n          - It fills.', 'expect: []'))

    def test_step_that_parses_as_a_mapping(self) -> None:
        """A step that YAML reads as a mapping, because of a colon followed by a space, is a problem."""
        self._assert_one_problem('"steps" item 1 must be non-empty text',
                                 CASE.replace('- Click.', '- Note: click.'))

    def test_duplicate_key(self) -> None:
        """A case that repeats a field is a problem, rather than the second value silently winning."""
        self._assert_one_problem('found duplicate key "title"', CASE.replace('title: Fills', 'title: A\n        title: B'))

    def test_yaml_syntax_error(self) -> None:
        """A file YAML can't parse is a problem naming the file."""
        self._assert_one_problem('fill.yaml', CASE.replace('- It fills.', '- "Fill" fills.'))

    def test_problems_across_files(self) -> None:
        """Problems are collected from every file, rather than stopping at the first."""
        self._write_area(cases=CASE.replace('priority: core', 'priority: high'))
        self._write_area('tool/brush.yaml', AREA_HEADER.replace('tool.fill', 'tool.brush'),
                         CASE.replace('tool.fill', 'tool.brush').replace('backend: none', 'backend: forge'))
        problems = self._problems()
        self.assertEqual(len(problems), 2, problems)
