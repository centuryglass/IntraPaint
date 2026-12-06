"""Checks that every secondary window scene in `test/ui/window_capture.py` builds and renders at each of its sizes, so
`scripts/capture_ui.py --windows` keeps working as the windows change."""
import sys

from PySide6.QtWidgets import QApplication

from intrapaint.ui.modal.controls_column import ControlsColumn

from test.base_test_case import IntraPaintTestCase
from test.ui.panel_capture import find_layout_problems, mock_app_controller
from test.ui.window_capture import capture_window, release_window, window_scenes

app = QApplication.instance() or QApplication(sys.argv)

# Scenes whose controls sit in a ControlsColumn, which must never cut them off:
CONTROLS_COLUMN_SCENE_PREFIXES = ('resize_canvas', 'image_scale_', 'filter_')


class WindowCaptureTest(IntraPaintTestCase):
    """Builds and renders every window scene for a mock-mode AppController."""

    def setUp(self) -> None:
        super().setUp()
        self.controller = mock_app_controller(self.app_config, self.cache, self.key_config, self.a1111_config)

    def test_every_window_scene_renders(self) -> None:
        """Each scene builds a window that renders a non-empty image at every size it lists."""
        scenes = window_scenes(self.controller, self.app_config, self.cache, self.key_config)
        self.assertGreater(len(scenes), 0)
        for scene in scenes:
            with self.subTest(window=scene.name), scene.context():
                window = scene.build(self.controller)
                try:
                    for size_name, size in scene.sizes(window).items():
                        image = capture_window(window, size)
                        self.assertFalse(image.isNull(), size_name)
                        self.assertGreater(image.width(), 0, size_name)
                finally:
                    release_window(window)

    def test_controls_column_scenes_are_not_clipped(self) -> None:
        """No widget in a dialog with a controls column is cut off at any size its scene lists.

        `find_layout_problems` measures clipping only below a scroll area's viewport, so the test also checks that
        each column's controls fit its viewport's width.
        """
        scenes = [scene for scene in window_scenes(self.controller, self.app_config, self.cache, self.key_config)
                  if scene.name.startswith(CONTROLS_COLUMN_SCENE_PREFIXES)]
        self.assertGreater(len(scenes), 0)
        for scene in scenes:
            with self.subTest(window=scene.name), scene.context():
                window = scene.build(self.controller)
                try:
                    for size_name, size in scene.sizes(window).items():
                        capture_window(window, size)
                        clipped = [problem for problem in find_layout_problems(window)
                                   if problem.startswith('clipped:')]
                        self.assertEqual(clipped, [], size_name)
                        for column in window.findChildren(ControlsColumn):
                            controls = column.widget()
                            assert controls is not None
                            self.assertLessEqual(controls.width(), column.viewport().width(), size_name)
                finally:
                    release_window(window)
