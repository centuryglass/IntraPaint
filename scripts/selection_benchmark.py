"""Times selection layer operations and measures their memory, to compare selection performance between commits.

Usage:
    python scripts/selection_benchmark.py [--repo PATH ...] [--only NAME ...] [--repeat N] [--json OUT]

Each `--repo` is an IntraPaint checkout with `image_fill` built; the default is this checkout. Every scenario runs in
a fresh subprocess, importing the checkout's own `intrapaint/` and `test/`, so one script can compare commits whose APIs
differ: the scenarios reach changed APIs through the adapters below, which try the newer location first.

Each timed operation reports:
- the median wall time of `--repeat` runs, with the selection reset between runs;
- peak RSS growth during one run (`VmHWM` after resetting it through `/proc/self/clear_refs`), so Linux only;
- RSS retained after the run, with `malloc_trim` called first so freed buffers don't count.

Timings are noisy and machine-dependent: compare checkouts measured in the same invocation, not across machines.
"""
import argparse
import contextlib
import ctypes
import gc
import json
import os
import statistics
import string
import subprocess
import sys
import tempfile
import time
from typing import Any, Callable, Optional

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

LARGE = 8000
"""Canvas width and height for the large-canvas scenarios."""
SMALL = 1000
"""Canvas width and height for the small-canvas scenarios."""
REGION_CANVAS = 4000
"""Canvas width and height for the many-regions scenarios."""
REGION_SPACING = 20
"""Distance between the 2x2 dots of the many-regions mask: (REGION_CANVAS / REGION_SPACING)^2 = 40,000 regions."""
RECT_SELECTION = (3000, 3000, 500, 500)
"""The existing selection most scenarios start from: a 500x500 rectangle near the canvas center."""


# ---- Measurement, run inside the scenario subprocess ----

def _rss_kb(field: str) -> int:
    with open('/proc/self/status', encoding='utf-8') as status:
        for line in status:
            if line.startswith(field + ':'):
                return int(line.split()[1])
    raise RuntimeError(f'{field} missing from /proc/self/status')


def _trim() -> None:
    gc.collect()
    with contextlib.suppress(OSError, AttributeError):
        ctypes.CDLL('libc.so.6').malloc_trim(0)


def _reset_peak() -> None:
    with open('/proc/self/clear_refs', 'w', encoding='utf-8') as clear_refs:
        clear_refs.write('5')


class Recorder:
    """Collects one scenario's measurements."""

    def __init__(self, repeat: int) -> None:
        self.repeat = repeat
        self.results: list[dict[str, Any]] = []

    def measure(self, label: str, operation: Callable[[], Any], reset: Optional[Callable[[], Any]] = None,
                repeat: Optional[int] = None, warmup: bool = True) -> None:
        """Runs `reset` then `operation` `repeat` times, timing only `operation`. Memory comes from the first timed
           run. With `warmup`, one untimed run comes first, so one-time initialization isn't measured."""
        times = []
        peak_mb = retained_mb = 0.0
        if warmup:
            if reset is not None:
                reset()
            operation()
        for i in range(repeat or self.repeat):
            if reset is not None:
                reset()
            _trim()
            before = _rss_kb('VmRSS')
            _reset_peak()
            start = time.perf_counter()
            operation()
            times.append(time.perf_counter() - start)
            if i == 0:
                peak_mb = (_rss_kb('VmHWM') - before) / 1024
                _trim()
                retained_mb = (_rss_kb('VmRSS') - before) / 1024
        self.results.append({'label': label, 'ms': statistics.median(times) * 1000, 'peak_mb': peak_mb,
                             'retained_mb': retained_mb})

    def record(self, label: str, ms: Optional[float] = None, peak_mb: Optional[float] = None,
               retained_mb: Optional[float] = None) -> None:
        """Adds a measurement taken by the scenario itself."""
        self.results.append({'label': label, 'ms': ms, 'peak_mb': peak_mb, 'retained_mb': retained_mb})


# ---- Scenario environment ----

def _setup_environment() -> None:
    """Prepares Qt and an AppContext the way conftest.py does, without pytest."""
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    user_dirs = tempfile.mkdtemp(prefix='intrapaint-benchmark-')
    os.environ['INTRAPAINT_DATA_DIR'] = os.path.join(user_dirs, 'data')
    os.environ['INTRAPAINT_LOG_DIR'] = os.path.join(user_dirs, 'log')
    from PySide6.QtWidgets import QApplication  # pylint: disable=import-outside-toplevel
    if QApplication.instance() is None:
        QApplication([])
    from test.base_test_case import install_test_context  # pylint: disable=import-outside-toplevel
    install_test_context()


def _image_stack(size: int) -> Any:
    """Returns an empty square ImageStack that reads the installed context's configs."""
    from PySide6.QtCore import QSize  # pylint: disable=import-outside-toplevel
    from intrapaint.image.layers.image_stack import ImageStack  # pylint: disable=import-outside-toplevel
    from intrapaint.undo_stack import UndoStack  # pylint: disable=import-outside-toplevel
    from intrapaint.config.application_config import AppConfig  # pylint: disable=import-outside-toplevel
    from intrapaint.config.cache import Cache  # pylint: disable=import-outside-toplevel
    from intrapaint.app_context import current_context  # pylint: disable=import-outside-toplevel
    context = current_context()
    canvas = QSize(size, size)
    return ImageStack(canvas, QSize(min(size, 1024), min(size, 1024)), QSize(8, 8), canvas, UndoStack(),
                      context.service(AppConfig), context.service(Cache))


def _selection_image(size: int, rects: list[tuple[int, int, int, int]]) -> Any:
    """Returns a canvas-sized ARGB image selecting the given rectangles, for `SelectionLayer.image`."""
    from PySide6.QtCore import QRect, Qt  # pylint: disable=import-outside-toplevel
    from PySide6.QtGui import QImage, QPainter  # pylint: disable=import-outside-toplevel
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    for rect in rects:
        painter.fillRect(QRect(*rect), Qt.GlobalColor.red)
    painter.end()
    return image


def _region_image(size: int) -> Any:
    """Returns a selection image of 2x2 dots every REGION_SPACING pixels."""
    import numpy as np  # pylint: disable=import-outside-toplevel
    from PySide6.QtGui import QImage  # pylint: disable=import-outside-toplevel
    from intrapaint.util.visual.image_utils import image_data_as_numpy_8bit  # pylint: disable=import-outside-toplevel
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    array = image_data_as_numpy_8bit(image)
    array[:] = 0
    dots = np.zeros((size, size), dtype=bool)
    for offset in (0, 1):
        for offset2 in (0, 1):
            dots[offset::REGION_SPACING, offset2::REGION_SPACING] = True
    array[dots] = (0, 0, 255, 255)
    return image


def _set_selection(image_stack: Any, image: Any) -> None:
    from intrapaint.undo_stack import UndoStack  # pylint: disable=import-outside-toplevel
    image_stack.selection_layer.image = image
    UndoStack().clear()


def _dab(selection_layer: Any, x: int, y: int) -> None:
    """Selects a 4x4 square through a bounded borrow, the way brush strokes edit the selection."""
    from PySide6.QtCore import QRect, Qt  # pylint: disable=import-outside-toplevel
    from PySide6.QtGui import QPainter  # pylint: disable=import-outside-toplevel
    bounds = QRect(x, y, 4, 4)
    with selection_layer.borrow_image(bounds) as image:
        painter = QPainter(image)
        painter.fillRect(bounds, Qt.GlobalColor.red)
        painter.end()


# ---- Adapters for APIs that moved during #260's development ----

def _content_ops(image_stack: Any) -> dict[str, Callable[..., Any]]:
    """Returns fill/stroke/copy/clear functions bound to an image stack, from whichever module has them."""
    try:
        from intrapaint.image.layers import layer_content_ops as ops  # pylint: disable=import-outside-toplevel
        stroke_position = ops.StrokePosition
        clipboard = image_stack.clipboard
        return {
            'fill': lambda color: ops.fill_selected(image_stack, color),
            'stroke': lambda color, width: ops.stroke_selection(image_stack, color, width, stroke_position.CENTER),
            'clear': lambda: ops.clear_selected(image_stack),
            'copy': clipboard.copy_selected,
            'copy_merged': clipboard.copy_merged,
            'mask': lambda layer: ops.get_layer_selection_mask(image_stack, layer),
        }
    except ImportError:
        from intrapaint.image.layers.image_stack import StrokePosition  # pylint: disable=import-outside-toplevel
        return {
            'fill': image_stack.fill_selected,
            'stroke': lambda color, width: image_stack.stroke_selection(color, width, StrokePosition.CENTER),
            'clear': image_stack.clear_selected,
            'copy': image_stack.copy_selected,
            'copy_merged': image_stack.copy_merged,
            'mask': image_stack.get_layer_selection_mask,
        }


# ---- Scenarios ----

def scenario_whole_selection(rec: Recorder) -> None:
    """Select all, clear, invert, grow and shrink on the large canvas, starting from the 500x500 selection."""
    stack = _image_stack(LARGE)
    selection = stack.selection_layer
    rect_image = _selection_image(LARGE, [RECT_SELECTION])

    def _rect() -> None:
        _set_selection(stack, rect_image)

    rec.measure('select all (from empty)', selection.select_all, reset=lambda: selection.clear(False))
    rec.measure('clear (from select all)', selection.clear, reset=selection.select_all)
    rec.measure('invert 500x500 selection', selection.invert_selection, reset=_rect)
    rec.measure('grow 500x500 selection by 10px', lambda: selection.grow_or_shrink_selection(10), reset=_rect)
    rec.measure('shrink 500x500 selection by 10px', lambda: selection.grow_or_shrink_selection(-10), reset=_rect)


def scenario_undo_memory(rec: Recorder) -> None:
    """RSS that 20 select-all/clear undo steps hold on the large canvas, and undo time."""
    from intrapaint.undo_stack import UndoStack  # pylint: disable=import-outside-toplevel
    stack = _image_stack(LARGE)
    selection = stack.selection_layer
    _set_selection(stack, _selection_image(LARGE, [RECT_SELECTION]))

    def _steps() -> None:
        for _ in range(10):
            selection.select_all()
            selection.clear()
    rec.measure('10x (select all + clear), undo kept', _steps, repeat=1, warmup=False)
    rec.measure('undo one step (clear -> select all)', UndoStack().undo, repeat=1, warmup=False)


def scenario_small_edit(rec: Recorder) -> None:
    """A 4x4 bounded edit on small, large and many-region selections."""
    for label, size, image_fn in (('1000x1000, 500x500 selected', SMALL, lambda: _selection_image(SMALL, [
                                      (250, 250, 500, 500)])),
                                  ('8000x8000, 500x500 selected', LARGE, lambda: _selection_image(LARGE, [
                                      RECT_SELECTION])),
                                  ('4000x4000, 40,000 regions', REGION_CANVAS, lambda: _region_image(REGION_CANVAS))):
        stack = _image_stack(size)
        _set_selection(stack, image_fn())
        selection = stack.selection_layer
        rec.measure(f'4x4 dab, {label}', lambda s=selection: _dab(s, 405, 405), repeat=rec.repeat * 4,
                    reset=lambda s=selection: _dab(s, 405, 405))
        del stack, selection
        _trim()


def scenario_set_image(rec: Recorder) -> None:
    """Replacing the whole selection: outline tracing cost by region count."""
    stack = _image_stack(REGION_CANVAS)
    regions = _region_image(REGION_CANVAS)
    rect = _selection_image(REGION_CANVAS, [(1000, 1000, 500, 500)])
    selection = stack.selection_layer
    rec.measure('set image: 40,000 regions on 4000x4000', lambda: setattr(selection, 'image', regions),
                reset=lambda: selection.clear(False))
    rec.measure('set image: one 500x500 rect on 4000x4000', lambda: setattr(selection, 'image', rect),
                reset=lambda: selection.clear(False))


def _reads(rec: Recorder, small_layer: bool) -> None:
    # pylint: disable=import-outside-toplevel
    from PySide6.QtGui import QColor, QImage, QTransform
    from intrapaint.undo_stack import UndoStack
    stack = _image_stack(LARGE)
    if small_layer:
        image = QImage(1000, 1000, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QColor(40, 80, 120))
        layer = stack.create_layer(image_data=image, transform=QTransform.fromTranslate(2750, 2750))
    else:
        layer = stack.create_layer()
        with layer.borrow_image() as image:
            image.fill(QColor(40, 80, 120))
    _set_selection(stack, _selection_image(LARGE, [RECT_SELECTION]))
    stack.active_layer = layer
    ops = _content_ops(stack)
    undo = UndoStack()

    def _undo_all() -> None:
        while undo.undo_count() > 0:
            undo.undo()
    rec.measure('layer selection mask', lambda: ops['mask'](layer))
    rec.measure('fill selection', lambda: ops['fill'](QColor(255, 0, 0)), reset=_undo_all)
    rec.measure('stroke selection, 4px centered', lambda: ops['stroke'](QColor(255, 0, 0), 4), reset=_undo_all)
    rec.measure('copy selected', ops['copy'])
    rec.measure('copy merged', ops['copy_merged'])
    rec.measure('clear selected', ops['clear'], reset=_undo_all)


def scenario_reads(rec: Recorder) -> None:
    """Edits that read the selection, with the 500x500 selection and one canvas-sized layer on the large canvas.
       Peak and kept memory include the layer's own undo copies."""
    _reads(rec, False)


def scenario_reads_small_layer(rec: Recorder) -> None:
    """The `reads` edits on a 1000x1000 layer over the 500x500 selection, so the selection's own cost dominates."""
    _reads(rec, True)


class _ToolHarness:
    """Builds ToolTestCase's image panel and tool controller on a large canvas, viewed at 1/10 scale."""

    def __init__(self, size: int) -> None:
        from test.tools.tool_test_case import ToolTestCase  # pylint: disable=import-outside-toplevel
        from PySide6.QtCore import QSize  # pylint: disable=import-outside-toplevel

        class _Case(ToolTestCase):
            IMAGE_SIZE = QSize(size, size)

            def runTest(self) -> None:  # pylint: disable=invalid-name
                """Unused: the harness calls setUp and the mouse helpers directly."""

        self.case = _Case()
        self.case.setUp()
        self.case.image_panel.resize(1000, 1000)
        self.case.image_viewer.scene_scale = 0.1


def _tool_scenario(rec: Recorder, tool_name: str) -> None:
    # pylint: disable=import-outside-toplevel
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QColor
    from intrapaint.config.cache import Cache
    from intrapaint.undo_stack import UndoStack
    from intrapaint.util.visual.selection_mode import SelectionMode
    harness = _ToolHarness(LARGE)
    case = harness.case
    stack = case.image_stack
    layer = stack.create_layer()
    rect_image = _selection_image(LARGE, [RECT_SELECTION])

    def _reset() -> None:
        _set_selection(stack, rect_image)

    if tool_name == 'shape':
        from intrapaint.tools.shape_selection_tool import ShapeSelectionTool
        case.activate_tool(ShapeSelectionTool(stack, case.image_viewer, case.app_config, case.cache, case.key_config))
        drag = [QPoint(3300, 3300), QPoint(3500, 3500), QPoint(3700, 3700)]
        for mode in (SelectionMode.ADD, SelectionMode.REPLACE, SelectionMode.INTERSECT):
            case.set_selection_mode(mode)
            rec.measure(f'rectangle selection drag, {mode.name}', lambda: case.mouse_drag(drag), reset=_reset)
    elif tool_name == 'brush':
        from intrapaint.tools.selection_brush_tool import SelectionBrushTool
        case.cache.set(Cache.SELECTION_BRUSH_SIZE, 20)
        case.activate_tool(SelectionBrushTool(stack, case.image_viewer, case.app_config, case.cache, case.key_config))
        stroke = [QPoint(3400 + i * 10, 3400) for i in range(10)]
        rec.measure('selection brush stroke, 10 points', lambda: case.mouse_drag(stroke), reset=_reset)
    elif tool_name == 'wand':
        from intrapaint.tools.magic_wand_tool import MagicWandTool
        from intrapaint.util.visual.magic_wand_area import FillArea
        from PySide6.QtGui import QPainter
        with layer.borrow_image() as image:
            image.fill(QColor(255, 255, 255))
            painter = QPainter(image)
            painter.fillRect(4000, 4000, 300, 300, QColor(0, 0, 0))
            painter.end()
        case.cache.set(Cache.FILL_THRESHOLD, 0.0)
        case.cache.set(Cache.SAMPLE_MERGED, False)
        case.cache.set(Cache.SELECTION_FILL_AREA, FillArea.CONNECTED.value)
        case.activate_tool(MagicWandTool(stack, case.image_viewer, case.app_config, case.cache, case.key_config))
        case.set_selection_mode(SelectionMode.ADD)
        rec.measure('magic wand click (300x300 area), ADD', lambda: case.mouse_drag([QPoint(4100, 4100)]),
                    reset=_reset)
    UndoStack().clear()


def scenario_shape_tool(rec: Recorder) -> None:
    """Rectangle selection tool drags in three modes, on the large canvas with the 500x500 selection."""
    _tool_scenario(rec, 'shape')


def scenario_selection_brush(rec: Recorder) -> None:
    """A selection brush stroke on the large canvas with the 500x500 selection."""
    _tool_scenario(rec, 'brush')


def scenario_magic_wand(rec: Recorder) -> None:
    """A magic wand click on the large canvas with the 500x500 selection."""
    _tool_scenario(rec, 'wand')


SCENARIOS: dict[str, Callable[[Recorder], None]] = {
    'whole_selection': scenario_whole_selection,
    'undo_memory': scenario_undo_memory,
    'small_edit': scenario_small_edit,
    'set_image': scenario_set_image,
    'reads': scenario_reads,
    'reads_small_layer': scenario_reads_small_layer,
    'shape_tool': scenario_shape_tool,
    'selection_brush': scenario_selection_brush,
    'magic_wand': scenario_magic_wand,
}


def _run_scenario(name: str, repeat: int) -> None:
    sys.path.insert(0, os.getcwd())
    _setup_environment()
    rec = Recorder(repeat)
    try:
        SCENARIOS[name](rec)
    except Exception as err:  # pylint: disable=broad-exception-caught
        rec.record(f'ERROR: {type(err).__name__}: {err}')
    print('RESULTS ' + json.dumps(rec.results), flush=True)
    os._exit(0)  # Skips Qt teardown, which can crash with live widgets.


# ---- Driver ----

def _describe(repo: str) -> str:
    result = subprocess.run(['git', '-C', repo, 'log', '-1', '--format=%h %s'], capture_output=True, text=True,
                            check=False)
    return result.stdout.strip() or repo


def _format(value: Optional[float], unit: str) -> str:
    return '-' if value is None else f'{value:.1f}{unit}' if value < 100 else f'{value:.0f}{unit}'


def main() -> None:
    """Runs every requested scenario on every checkout and prints a Markdown table."""
    parser = argparse.ArgumentParser(description=__doc__.split('\n', maxsplit=1)[0])
    parser.add_argument('--repo', action='append', help='IntraPaint checkout to measure; repeat to compare')
    parser.add_argument('--only', action='append', choices=sorted(SCENARIOS), help='scenario to run; repeatable')
    parser.add_argument('--repeat', type=int, default=5, help='timed runs per operation (median reported)')
    parser.add_argument('--json', help='also write the raw results to this file')
    parser.add_argument('--scenario', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.scenario:
        _run_scenario(args.scenario, args.repeat)
        return
    repos = [os.path.abspath(repo) for repo in (args.repo or [PROJECT_ROOT])]
    names = args.only or list(SCENARIOS)
    results: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for repo in repos:
        results[repo] = {}
        for name in names:
            print(f'{_describe(repo)}: {name}', file=sys.stderr, flush=True)
            proc = subprocess.run([sys.executable, os.path.abspath(__file__), '--scenario', name, '--repeat',
                                   str(args.repeat)], cwd=repo, capture_output=True, text=True, check=False)
            lines = [line for line in proc.stdout.splitlines() if line.startswith('RESULTS ')]
            if not lines:
                results[repo][name] = [{'label': f'ERROR: exit {proc.returncode}: {proc.stderr[-500:]}', 'ms': None,
                                        'peak_mb': None, 'retained_mb': None}]
            else:
                results[repo][name] = json.loads(lines[-1][len('RESULTS '):])
    if args.json:
        with open(args.json, 'w', encoding='utf-8') as out:
            json.dump({_describe(repo): data for repo, data in results.items()}, out, indent=2)
    for index, repo in enumerate(repos):
        print(f'- **{string.ascii_uppercase[index]}:** `{_describe(repo)}`')
    columns = ''.join(f' {string.ascii_uppercase[i]} |' for i in range(len(repos)))
    for title, cell in (('Median time', lambda row: _format(row['ms'], ' ms')),
                        ('Peak / kept RSS growth', lambda row: f"{_format(row['peak_mb'], ' MB')} / "
                                                               f"{_format(row['retained_mb'], ' MB')}")):
        print(f'\n### {title}\n')
        print('| Scenario | Operation |' + columns)
        print('|' + ' --- |' * (2 + len(repos)))
        for name in names:
            labels = list(dict.fromkeys(row['label'] for repo in repos for row in results[repo][name]))
            for label in labels:
                cells = []
                for repo in repos:
                    row = next((r for r in results[repo][name] if r['label'] == label), None)
                    cells.append('-' if row is None else cell(row))
                print(f'| {name} | {label} | ' + ' | '.join(cells) + ' |')

if __name__ == '__main__':
    main()
